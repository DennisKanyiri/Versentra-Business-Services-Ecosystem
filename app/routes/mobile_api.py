"""Bearer-authenticated API used by the UOMS Flutter client."""

import hashlib
import hmac
import math
import re
import secrets
import time
import uuid
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeSerializer, URLSafeTimedSerializer
from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import check_password_hash

from ..models import db
from ..models.core.business_connections import BusinessConnection, ConnectionStatus
from ..models.core.StkPushAttempt import StkPushAttempt
from ..models.core.stk_push_configuration import StkPushConfiguration
from ..models.core.modules import Module, ModuleStatus
from ..models.core.organization_modules import (
    ModuleSubscriptionStatus,
    OrganizationModule,
)
from ..models.core.organizations import Organization, OrganizationStatus
from ..models.core.users import AccountStatus, User
from ..models.mobile import (
    MobileBusinessJoinRequest,
    MobileConversation,
    MobileCustomerNotification,
    MobileMessage,
    MobileOtpChallenge,
    MobilePayment,
    MobileQrNonce,
    MobileUser,
    MobileUserBusinessJoinRequest,
    MobileUserConversation,
    MobileUserDevice,
    MobileUserMessage,
    MobileUserNotification,
    MobileUserPhone,
)
from ..models.core.user_preferences import WorkspaceNotification
from ..models.modules.property.leases import PropertyLease
from ..models.modules.property.policies import PropertyLeasePolicySnapshot, PropertyPolicy
from ..models.modules.property.properties import Property
from ..models.modules.property.tenants import Tenant
from ..models.modules.property.units import PropertyUnit, UNIT_TYPES
from ..models.modules.property.availability_requests import PropertyAvailabilityRequest
from ..models.modules.property.maintenance import PropertyMaintenance
from ..models.modules.property.property_expenses import PropertyExpense
from ..models.modules.property.expense_allocation import (
    expense_amount_per_lease,
    expense_applies_to_unit as _shared_expense_applies_to_unit,
    expense_lease_count,
    expense_monthly_amount_per_lease,
    period_window,
)
from ..models.modules.property.rent_payments import PropertyRentPayment
from ..security.workspace_permissions import (
    has_any_workspace_permission,
    has_workspace_permission,
    workspace_permission_codes,
)
from .billing import expire_billing_state, get_workspace_billing_state
from .integrations import send_mobile_otp
from ..services.customer_messaging import staff_can_access_customer_conversation
from ..services.integration_security import CredentialStorageUnavailable, decrypt_secret, encryption_available
from ..services import stk_payments
from ..services.stk_payments import DuplicatePending, ProviderUnavailable
from ..services.property_connections import (
    active_lease_for_tenant,
    is_property_connection,
    property_connection_has_active_tenancy,
    reconcile_property_connection,
)


mobile_api_bp = Blueprint("mobile_api", __name__, url_prefix="/api/v1")


@mobile_api_bp.errorhandler(404)
def mobile_not_found(_error_value):
    return _error("The requested mobile API resource was not found.", 404)


@mobile_api_bp.errorhandler(405)
def mobile_method_not_allowed(_error_value):
    return _error("The HTTP method is not supported for this mobile API resource.", 405)


@mobile_api_bp.errorhandler(500)
def mobile_internal_error(_error_value):
    return _error("The mobile API request could not be completed.", 500)
ACCESS_TOKEN_TTL_SECONDS = 365 * 24 * 60 * 60
QR_MAX_LIFETIME_SECONDS = 30 * 24 * 60 * 60
_ACTIVE_SUBSCRIPTIONS = (
    ModuleSubscriptionStatus.ACTIVE,
    ModuleSubscriptionStatus.TRIAL,
)
_mobile_auth_attempts = {}


def _mobile_rate_limited(key, *, limit, window_seconds):
    now = time.time()
    attempts = [
        value for value in _mobile_auth_attempts.get(key, [])
        if now - value < window_seconds
    ]
    attempts.append(now)
    _mobile_auth_attempts[key] = attempts
    return len(attempts) > limit


def _error(message, status):
    return jsonify({"error": message}), status


def _token_serializer():
    return URLSafeTimedSerializer(
        current_app.config["SECRET_KEY"], salt="uoms-mobile-access-token"
    )


def _optional_mobile_identity():
    """Resolve a valid customer identity when a public request includes a token."""
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not token.strip():
        return None, None
    try:
        payload = _token_serializer().loads(
            token.strip(), max_age=ACCESS_TOKEN_TTL_SECONDS
        )
    except (BadSignature, SignatureExpired):
        return None, None
    try:
        user_id = int(payload.get("sub"))
    except (AttributeError, TypeError, ValueError):
        return None, None
    if payload.get("identity_type") == "mobile_customer":
        mobile_user = db.session.get(MobileUser, user_id)
        return (mobile_user, None) if mobile_user and mobile_user.status == "active" else (None, None)
    user = db.session.get(User, user_id)
    if (
        user is None
        or user.account_status != AccountStatus.ACTIVE
        or user.organization is None
        or user.organization.status != OrganizationStatus.ACTIVE
    ):
        return None, None
    return None, user


def _qr_serializer():
    return URLSafeSerializer(current_app.config["SECRET_KEY"], salt="uoms-mobile-qr-v1")


def _active_organization(organization_id):
    return Organization.query.filter_by(
        id=organization_id, status=OrganizationStatus.ACTIVE
    ).first()


def _workspace_billing_active(organization_id):
    subscription = get_workspace_billing_state(organization_id)
    return bool(subscription and not expire_billing_state(subscription))


def _mobile_identity():
    return getattr(g, "mobile_customer", None) or getattr(g, "mobile_api_user", None)


def _mobile_identity_filter():
    mobile_user = getattr(g, "mobile_customer", None)
    identity = mobile_user or g.mobile_api_user
    return {"mobile_user_id" if mobile_user else "user_id": identity.id}


def _identity_name(identity):
    return identity.full_name if isinstance(identity, MobileUser) else identity.name


def _new_connection_access_token(connection):
    """Create a high-entropy bearer credential scoped to one connection."""
    token = secrets.token_urlsafe(32)
    connection.mobile_access_token_hash = hashlib.sha256(
        token.encode("utf-8")
    ).hexdigest()
    return token


def _has_active_connection(user, organization_id, module_id=None):
    if not _workspace_billing_active(organization_id):
        return None
    identity_filter = (
        {"mobile_user_id": user.id}
        if isinstance(user, MobileUser)
        else {"user_id": user.id}
    )
    query = BusinessConnection.query.filter_by(
        **identity_filter,
        organization_id=organization_id,
        status=ConnectionStatus.ACTIVE,
    )
    if module_id is not None:
        query = query.filter_by(module_id=module_id)
    connection = query.first()
    if (
        connection is not None
        and is_property_connection(connection)
        and not property_connection_has_active_tenancy(connection)
    ):
        return None
    return connection


def _active_connected_organization_ids(user):
    connections = BusinessConnection.query.filter_by(
        user_id=user.id, status=ConnectionStatus.ACTIVE
    ).all()
    organization_ids = {user.organization_id}
    for connection in connections:
        if (
            connection.organization_id
            and _active_organization(connection.organization_id)
            and _workspace_billing_active(connection.organization_id)
            and Module.query.filter_by(
                id=connection.module_id, status=ModuleStatus.ACTIVE
            ).first()
        ):
            organization_ids.add(connection.organization_id)
    return organization_ids


def _customer_visible_properties_query():
    """Properties offered by active organizations with Property Management."""
    return (
        Property.query.join(Organization, Property.organization_id == Organization.id)
        .join(OrganizationModule, OrganizationModule.organization_id == Organization.id)
        .join(Module, Module.id == OrganizationModule.module_id)
        .filter(
            Module.name == "Property Management",
            Module.status == ModuleStatus.ACTIVE,
            OrganizationModule.status.in_(_ACTIVE_SUBSCRIPTIONS),
            or_(
                OrganizationModule.expires_at.is_(None),
                OrganizationModule.expires_at > datetime.utcnow(),
            ),
            Property.is_active.is_(True),
            db.func.lower(Property.status) == "active",
            Property.archived_at.is_(None),
            Organization.status == OrganizationStatus.ACTIVE,
        )
        .distinct()
    )


def _available_customer_units_query(property_id):
    """Return vacant, unleased units for one customer-visible property."""
    active_leases = db.session.query(PropertyLease.unit_id).filter(
        PropertyLease.status.in_(("active", "expiring_soon"))
    )
    return PropertyUnit.query.filter(
        PropertyUnit.property_id == property_id,
        db.func.lower(PropertyUnit.status).in_(("vacant", "available")),
        ~PropertyUnit.id.in_(active_leases),
    )


def _customer_available_units_query(property_ids=None):
    """Vacant units attached to properties visible in public mobile discovery."""
    visible_property_ids = (
        _customer_visible_properties_query().with_entities(Property.id).subquery()
    )
    active_leases = db.session.query(PropertyLease.unit_id).filter(
        PropertyLease.status.in_(("active", "expiring_soon"))
    )
    units = PropertyUnit.query.filter(
        PropertyUnit.property_id.in_(db.session.query(visible_property_ids.c.id)),
        db.func.lower(PropertyUnit.status).in_(("vacant", "available")),
        ~PropertyUnit.id.in_(active_leases),
    )
    if property_ids is not None:
        if not property_ids:
            return units.filter(False)
        units = units.filter(PropertyUnit.property_id.in_(property_ids))
    return units


def _require_permission(*permission_codes):
    if has_any_workspace_permission(g.mobile_api_user, permission_codes):
        return None
    return _error("The account lacks permission for this operation.", 403)


def mobile_token_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        authorization = request.headers.get("Authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.casefold() != "bearer" or not token.strip():
            return _error("A bearer access token is required.", 401)
        try:
            payload = _token_serializer().loads(
                token.strip(), max_age=ACCESS_TOKEN_TTL_SECONDS
            )
        except SignatureExpired:
            return _error("The access token has expired.", 401)
        except BadSignature:
            return _error("The access token is invalid.", 401)

        user_id = payload.get("sub") if isinstance(payload, dict) else None
        try:
            user = User.query.filter_by(id=int(user_id)).first()
        except (TypeError, ValueError):
            user = None
        if (
            user is None
            or user.account_status != AccountStatus.ACTIVE
            or user.organization is None
            or user.organization.status != OrganizationStatus.ACTIVE
        ):
            return _error("An active organization account is required.", 401)
        g.mobile_api_user = user
        if not _workspace_billing_active(user.organization_id):
            return _error(
                "This workspace is unavailable until its plan payment is confirmed.",
                402,
            )
        return view(*args, **kwargs)

    return wrapped


def mobile_customer_token_required(view):
    """Authenticate a customer identity for customer-scoped API resources."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        authorization = request.headers.get("Authorization", "")
        scheme, _, token = authorization.partition(" ")
        if scheme.casefold() != "bearer" or not token.strip():
            return _error("A bearer access token is required.", 401)
        try:
            payload = _token_serializer().loads(
                token.strip(), max_age=ACCESS_TOKEN_TTL_SECONDS
            )
        except SignatureExpired:
            return _error("The access token has expired.", 401)
        except BadSignature:
            # New installations use opaque credentials scoped to one active
            # connection. The server stores only the credential digest.
            digest = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
            connection = BusinessConnection.query.filter_by(
                mobile_access_token_hash=digest,
                status=ConnectionStatus.ACTIVE,
            ).first()
            identity = (
                db.session.get(MobileUser, connection.mobile_user_id)
                if connection is not None and connection.mobile_user_id
                else None
            )
            if identity is None or identity.status != "active":
                return _error("The access token is invalid.", 401)
            if (
                connection.organization is None
                or connection.organization.status != OrganizationStatus.ACTIVE
                or connection.module is None
                or connection.module.status != ModuleStatus.ACTIVE
                or not _workspace_billing_active(connection.organization_id)
            ):
                return _error("This business connection is unavailable.", 401)
            if is_property_connection(connection) and not property_connection_has_active_tenancy(connection):
                return _error("An active property tenancy is required.", 403)
            g.mobile_customer = identity
            g.mobile_api_user = None
            g.mobile_connection = connection
            return view(*args, **kwargs)
        if not isinstance(payload, dict):
            return _error("The access token is invalid.", 401)
        try:
            identity_id = int(payload.get("sub"))
        except (TypeError, ValueError):
            return _error("The access token is invalid.", 401)

        identity_type = payload.get("identity_type")
        if identity_type in {"mobile_customer", "mobile_connection"}:
            identity = db.session.get(MobileUser, identity_id)
            if identity is None or identity.status != "active":
                return _error("An active mobile customer account is required.", 401)
            if identity_type == "mobile_connection":
                try:
                    connection_id = int(payload.get("connection_id"))
                except (TypeError, ValueError):
                    return _error("The connection credential is invalid.", 401)
                digest = hashlib.sha256(token.strip().encode("utf-8")).hexdigest()
                connection = BusinessConnection.query.filter_by(
                    id=connection_id,
                    mobile_user_id=identity.id,
                    mobile_access_token_hash=digest,
                    status=ConnectionStatus.ACTIVE,
                ).first()
                if (
                    connection is None
                    or connection.organization is None
                    or connection.organization.status != OrganizationStatus.ACTIVE
                    or connection.module is None
                    or connection.module.status != ModuleStatus.ACTIVE
                    or not _workspace_billing_active(connection.organization_id)
                ):
                    return _error("This business connection is unavailable.", 401)
                if is_property_connection(connection) and not property_connection_has_active_tenancy(connection):
                    return _error("An active property tenancy is required.", 403)
                g.mobile_connection = connection
            else:
                g.mobile_connection = None
            g.mobile_customer = identity
            g.mobile_api_user = None
            return view(*args, **kwargs)

        user = db.session.get(User, identity_id)
        if (
            user is None
            or user.account_status != AccountStatus.ACTIVE
            or user.organization is None
            or user.organization.status != OrganizationStatus.ACTIVE
        ):
            return _error("An active organization account is required.", 401)
        if not _workspace_billing_active(user.organization_id):
            return _error(
                "This workspace is unavailable until its plan payment is confirmed.",
                402,
            )
        g.mobile_api_user = user
        g.mobile_customer = None
        return view(*args, **kwargs)

    return wrapped


def issue_mobile_qr_payload(
    organization_id,
    module_id,
    purpose,
    *,
    amount=None,
    currency=None,
    description=None,
    lifetime_seconds=900,
):
    """Issue a signed, versioned QR and persist its single-use nonce.

    The caller owns the surrounding transaction and must commit the database
    session before distributing the returned payload.
    """
    if not isinstance(purpose, str) or purpose not in {"join", "pay"}:
        raise ValueError("QR purpose must be 'join' or 'pay'.")
    if not isinstance(lifetime_seconds, int) or not 60 <= lifetime_seconds <= QR_MAX_LIFETIME_SECONDS:
        raise ValueError("QR lifetime is outside the permitted range.")

    organization = _active_organization(organization_id)
    module = Module.query.filter_by(id=module_id, status=ModuleStatus.ACTIVE).first()
    enrollment = OrganizationModule.query.filter(
        OrganizationModule.organization_id == organization_id,
        OrganizationModule.module_id == module_id,
        OrganizationModule.status.in_(_ACTIVE_SUBSCRIPTIONS),
        or_(
            OrganizationModule.expires_at.is_(None),
            OrganizationModule.expires_at > datetime.utcnow(),
        ),
    ).first()
    if organization is None or module is None or enrollment is None:
        raise ValueError("An active organization and module are required.")

    normalized_amount = None
    normalized_currency = None
    if purpose == "pay":
        try:
            normalized_amount = Decimal(str(amount))
        except (InvalidOperation, TypeError, ValueError) as error:
            raise ValueError("A positive QR payment amount is required.") from error
        if not normalized_amount.is_finite() or normalized_amount <= 0:
            raise ValueError("A positive QR payment amount is required.")
        if normalized_amount.as_tuple().exponent < -2:
            raise ValueError("QR payment amounts support at most two decimal places.")
        normalized_amount = normalized_amount.quantize(Decimal("0.01"))
        if (
            not isinstance(currency, str)
            or len(currency) != 3
            or not currency.isascii()
            or not currency.isalpha()
        ):
            raise ValueError("A three-letter payment currency is required.")
        if normalized_amount >= Decimal("10000000000"):
            raise ValueError("QR payment amount exceeds the supported range.")
        normalized_currency = currency.upper()
    elif amount is not None or currency is not None:
        raise ValueError("Join QR payloads cannot contain payment details.")

    now = datetime.utcnow()
    nonce = secrets.token_urlsafe(24)
    expires_at = now + timedelta(seconds=lifetime_seconds)
    values = {
        "v": 1,
        "purpose": purpose,
        "organization_id": organization_id,
        "module_id": module_id,
        "nonce": nonce,
        "issued_at": int(now.replace(tzinfo=timezone.utc).timestamp()),
        "expires_at": int(expires_at.replace(tzinfo=timezone.utc).timestamp()),
        "amount": str(normalized_amount) if normalized_amount is not None else None,
        "currency": normalized_currency,
        "description": (description or "")[:255] or None,
    }
    token = _qr_serializer().dumps(values)
    db.session.add(
        MobileQrNonce(
            nonce=nonce,
            token_digest=hashlib.sha256(token.encode("utf-8")).hexdigest(),
            organization_id=organization_id,
            module_id=module_id,
            purpose=purpose,
            amount=values["amount"],
            currency=normalized_currency,
            description=values["description"],
            created_at=now,
            expires_at=expires_at,
        )
    )
    db.session.flush()
    return token


def _validated_qr(raw_payload):
    if not isinstance(raw_payload, str) or not raw_payload or len(raw_payload) > 4096:
        return None, _error("A valid server-issued QR payload is required.", 400)
    try:
        payload = _qr_serializer().loads(raw_payload)
    except BadSignature:
        return None, _error("The QR payload is invalid or was not issued by this server.", 400)
    if not isinstance(payload, dict) or payload.get("v") != 1:
        return None, _error("The QR payload version is unsupported.", 400)

    nonce = payload.get("nonce")
    try:
        organization_id = int(payload.get("organization_id"))
        module_id = int(payload.get("module_id"))
        expires_at = datetime.utcfromtimestamp(int(payload.get("expires_at")))
    except (TypeError, ValueError, OverflowError):
        return None, _error("The QR payload is invalid.", 400)
    if (
        not isinstance(payload.get("purpose"), str)
        or payload.get("purpose") not in {"join", "pay"}
        or not isinstance(nonce, str)
    ):
        return None, _error("The QR payload is invalid.", 400)
    if expires_at <= datetime.utcnow():
        return None, _error("The QR payload has expired.", 410)

    digest = hashlib.sha256(raw_payload.encode("utf-8")).hexdigest()
    record = MobileQrNonce.query.filter_by(
        nonce=nonce,
        token_digest=digest,
        organization_id=organization_id,
        module_id=module_id,
        purpose=payload["purpose"],
    ).first()
    if (
        record is None
        or record.expires_at <= datetime.utcnow()
        or record.amount != payload.get("amount")
        or record.currency != payload.get("currency")
        or record.description != payload.get("description")
        or not _active_organization(organization_id)
        or not _workspace_billing_active(organization_id)
        or Module.query.filter_by(
            id=module_id, status=ModuleStatus.ACTIVE
        ).first() is None
        or OrganizationModule.query.filter(
            OrganizationModule.organization_id == organization_id,
            OrganizationModule.module_id == module_id,
            OrganizationModule.status.in_(_ACTIVE_SUBSCRIPTIONS),
            or_(
                OrganizationModule.expires_at.is_(None),
                OrganizationModule.expires_at > datetime.utcnow(),
            ),
        ).first() is None
    ):
        return None, _error("The QR payload is expired or unavailable.", 410)
    return (payload, record), None


def _isoformat(value):
    return value.isoformat(timespec="seconds") + "Z"


def _normalize_mobile_phone(value):
    if not isinstance(value, str):
        return None
    raw = value.strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+"):
        normalized = "+" + digits
    elif digits.startswith("254") and len(digits) == 12:
        normalized = "+" + digits
    elif digits.startswith("0") and len(digits) == 10:
        normalized = "+254" + digits[1:]
    else:
        return None
    return normalized if re.fullmatch(r"\+[1-9]\d{7,14}", normalized) else None


def _phone_lookup_variants(phone):
    digits = phone.lstrip("+")
    variants = {phone, digits}
    if digits.startswith("254") and len(digits) == 12:
        variants.add("0" + digits[3:])
    return variants


def _send_mobile_otp(phone, code, email):
    return send_mobile_otp(phone, code, email)


def _mobile_user_json(user):
    return {
        "user_id": str(user.id),
        "full_name": user.full_name,
        "email": user.email,
        "phone": user.phone or "",
        "profile_image_url": None,
        "additional_phones": [
            {
                "phone_id": str(phone.id),
                "phone": phone.phone,
                "is_primary": False,
            }
            for phone in user.additional_phones
        ],
    }


@mobile_api_bp.post("/auth/guest")
def create_guest_session():
    """Create a lightweight customer identity without an OTP/login flow."""
    client_ip = request.remote_addr or "unknown"
    if _mobile_rate_limited(("guest-session-ip", client_ip), limit=30, window_seconds=60):
        return _error("Too many session requests. Try again shortly.", 429)

    user = MobileUser(
        full_name="Mobile customer",
        email=None,
        phone=None,
        email_verified=False,
        phone_verified=False,
        status="active",
    )
    db.session.add(user)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to create an anonymous mobile customer session.")
        return _error("A mobile session could not be created. Please try again.", 500)

    token = _token_serializer().dumps({"sub": user.id, "identity_type": "mobile_customer"})
    return jsonify({
        "token_type": "Bearer",
        "access_token": token,
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "profile": _mobile_user_json(user),
    }), 201


@mobile_api_bp.post("/auth/otp/request")
def request_phone_otp():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit phone verification details as JSON.", 400)
    mode = data.get("mode")
    phone = _normalize_mobile_phone(data.get("phone"))
    if not isinstance(mode, str) or mode not in {"login", "register"} or phone is None:
        return _error("Choose login or registration and enter a valid phone number.", 400)
    client_ip = request.remote_addr or "unknown"
    if (
        _mobile_rate_limited(("otp-request-ip", client_ip), limit=10, window_seconds=60)
        or _mobile_rate_limited(("otp-request-phone", phone), limit=3, window_seconds=600)
    ):
        return _error("Too many verification requests. Try again later.", 429)

    matches = MobileUser.query.filter(MobileUser.phone.in_(_phone_lookup_variants(phone))).all()
    user = next((row for row in matches if _normalize_mobile_phone(row.phone) == phone), None)
    full_name = email = None
    if mode == "login":
        if user is None or user.status != "active":
            return _error("No account uses this phone number. Register first.", 404)
        email = user.email
    else:
        full_name = data.get("full_name")
        email = data.get("email")
        if not isinstance(full_name, str) or not 1 <= len(full_name.strip()) <= 50:
            return _error("Enter your full name (up to 50 characters).", 400)
        if (
            not isinstance(email, str)
            or len(email.strip()) > 120
            or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email.strip())
        ):
            return _error("Enter a valid email address.", 400)
        email = email.strip().casefold()
        if user is not None:
            return _error("This phone number already has an account. Log in instead.", 409)
        if MobileUser.query.filter(db.func.lower(MobileUser.email) == email).first() is not None:
            return _error("This email address already has an account.", 409)

    code = f"{secrets.randbelow(1_000_000):06d}"
    digest = hashlib.sha256(
        f"{current_app.config['SECRET_KEY']}:{phone}:{code}".encode("utf-8")
    ).hexdigest()
    challenge = MobileOtpChallenge.query.filter_by(phone=phone).first()
    if challenge is None:
        challenge = MobileOtpChallenge(phone=phone)
        db.session.add(challenge)
    challenge.code_hash = digest
    challenge.mode = mode
    challenge.full_name = full_name.strip() if full_name else None
    challenge.email = email
    challenge.attempts = 0
    challenge.created_at = datetime.utcnow()
    challenge.expires_at = datetime.utcnow() + timedelta(minutes=10)
    try:
        db.session.commit()
        _send_mobile_otp(phone, code, email)
    except Exception:
        db.session.rollback()
        failed_challenge = MobileOtpChallenge.query.filter_by(phone=phone).first()
        if failed_challenge is not None:
            db.session.delete(failed_challenge)
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
        current_app.logger.exception("Unable to deliver a mobile verification code.")
        return _error("The verification code could not be sent. Try again later.", 503)
    return jsonify({"status": "code_sent", "expires_in": 600})


@mobile_api_bp.post("/auth/otp/verify")
def verify_phone_otp():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit the verification code as JSON.", 400)
    phone = _normalize_mobile_phone(data.get("phone"))
    code = data.get("code")
    if phone is None or not isinstance(code, str) or not re.fullmatch(r"\d{6}", code):
        return _error("Enter the six-digit code sent to your phone.", 400)
    if (
        _mobile_rate_limited(("otp-verify-ip", request.remote_addr or "unknown"), limit=20, window_seconds=60)
        or _mobile_rate_limited(("otp-verify-phone", phone), limit=10, window_seconds=60)
    ):
        return _error("Too many verification attempts. Try again later.", 429)
    challenge = MobileOtpChallenge.query.filter_by(phone=phone).first()
    if challenge is None or challenge.expires_at <= datetime.utcnow():
        return _error("That verification code has expired. Request a new one.", 410)
    if challenge.attempts >= 5:
        return _error("Too many incorrect codes. Request a new one.", 429)
    expected = hashlib.sha256(
        f"{current_app.config['SECRET_KEY']}:{phone}:{code}".encode("utf-8")
    ).hexdigest()
    if not hmac.compare_digest(challenge.code_hash, expected):
        challenge.attempts += 1
        db.session.commit()
        return _error("That verification code is incorrect.", 400)

    try:
        user = None
        if challenge.mode == "register":
            matches = MobileUser.query.filter(
                MobileUser.phone.in_(_phone_lookup_variants(phone))
            ).all()
            if any(_normalize_mobile_phone(row.phone) == phone for row in matches):
                return _error("This phone number already has an account. Log in instead.", 409)
            if MobileUser.query.filter(db.func.lower(MobileUser.email) == challenge.email).first():
                return _error("This email address already has an account.", 409)
            user = MobileUser(
                full_name=challenge.full_name,
                email=challenge.email,
                phone=phone,
                email_verified=False,
                phone_verified=True,
                status="active",
            )
            db.session.add(user)
        else:
            matches = MobileUser.query.filter(
                MobileUser.phone.in_(_phone_lookup_variants(phone))
            ).all()
            user = next(
                (row for row in matches if _normalize_mobile_phone(row.phone) == phone),
                None,
            )
            if user is None or user.status != "active":
                return _error("No account uses this phone number. Register first.", 404)
            user.phone_verified = True
            user.last_login = datetime.utcnow()
        db.session.delete(challenge)
        db.session.flush()
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _error("That phone number or email address is already registered.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to finish mobile phone verification.")
        return _error("Unable to finish sign-in. Please try again.", 500)

    token = _token_serializer().dumps({"sub": user.id, "identity_type": "mobile_customer"})
    return jsonify({
        "token_type": "Bearer",
        "access_token": token,
        "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        "profile": _mobile_user_json(user),
    })


def _enabled_organization_modules(organization_id):
    return (
        Module.query.join(OrganizationModule, OrganizationModule.module_id == Module.id)
        .filter(
            OrganizationModule.organization_id == organization_id,
            OrganizationModule.status.in_(_ACTIVE_SUBSCRIPTIONS),
            or_(
                OrganizationModule.expires_at.is_(None),
                OrganizationModule.expires_at > datetime.utcnow(),
            ),
            Module.status == ModuleStatus.ACTIVE,
        )
        .order_by(Module.name.asc())
        .all()
    )


def _business_public_id(organization):
    return f"BUS-{organization.id:06d}"


def _business_id_number(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"(?:BUS-)?(\d{1,10})", value.strip(), re.IGNORECASE)
    return int(match.group(1)) if match else None


def _module_wire_name(name):
    return {
        "property management": "property_management",
        "retail & commerce": "retail",
        "construction": "construction",
        "hospitality": "hospitality",
        "healthcare": "healthcare",
        "agriculture": "agriculture",
        "manufacturing": "manufacturing",
        "warehousing": "warehousing",
        "fleet & transport": "fleet_transport",
        "education": "education",
        "equipment & assets": "equipment_assets",
        "projects & contracts": "projects_contracts",
    }.get((name or "").casefold(), "unknown")


def _connection_json(connection, *, summary=None, access_token=None):
    status = getattr(connection.status, "value", connection.status).casefold()
    return {
        "relationship_id": str(connection.id),
        "business_id": _business_public_id(connection.organization),
        "business_name": connection.organization.name,
        "module": _module_wire_name(connection.module.name),
        "business_type": connection.organization.business_type or "",
        "logo_url": connection.organization.logo or None,
        "role": connection.relationship_type,
        "status": status if status in {"active", "pending"} else "inactive",
        "summary": summary,
        "created_at": connection.created_at.isoformat() if connection.created_at else None,
        # There is no connection-access audit field in the current model.
        "last_accessed_at": None,
        **({"access_token": access_token} if access_token else {}),
    }


def _reconcile_mobile_connections(rows, *, hide_ended_property_connections=False):
    visible = []
    changed = False
    for connection in rows:
        if is_property_connection(connection):
            _, updated = reconcile_property_connection(connection)
            changed = changed or updated
            if (
                hide_ended_property_connections
                and connection.status == ConnectionStatus.REVOKED
            ):
                continue
        visible.append(connection)

    if changed:
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception(
                "Unable to synchronize property business connections with current leases."
            )
            return None, _error("Property connections could not be refreshed. Try again.", 500)
    return visible, None


def _add_mobile_notification(identity, title, body, *, notification_type, details=None):
    notification_model = MobileUserNotification if isinstance(identity, MobileUser) else MobileCustomerNotification
    identity_field = (
        {"mobile_user_id": identity.id}
        if isinstance(identity, MobileUser)
        else {"user_id": identity.id}
    )
    db.session.add(notification_model(
        **identity_field,
        title=title,
        body=body,
        notification_type=notification_type,
        details=details or {},
    ))


def _add_workspace_notification(organization_id, event_type, message, *, actor_user_id=None, details=None):
    db.session.add(WorkspaceNotification(
        organization_id=organization_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        message=message,
        details=details or {},
    ))


def _notification_matches_connection(row, connection):
    details = row.details if isinstance(row.details, dict) else {}
    return (
        str(details.get("business_connection_id") or "") == str(connection.id)
        or details.get("business_id") == _business_public_id(connection.organization)
    )


@mobile_api_bp.get("/connections")
@mobile_customer_token_required
def customer_connections():
    identity = _mobile_identity()
    identity_filter = _mobile_identity_filter()
    scoped_connection = getattr(g, "mobile_connection", None)
    rows = (
        [scoped_connection]
        if scoped_connection is not None
        else BusinessConnection.query.filter_by(**identity_filter).all()
    )
    rows, error = _reconcile_mobile_connections(
        rows, hide_ended_property_connections=True
    )
    if error:
        return error
    items = []
    credentials_changed = False
    for row in rows:
        if row.organization is None or row.module is None:
            continue
        raw_token = None
        if (
            scoped_connection is None
            and isinstance(identity, MobileUser)
            and row.status == ConnectionStatus.ACTIVE
            and row.mobile_access_token_hash is None
        ):
            raw_token = _new_connection_access_token(row)
            credentials_changed = True
        items.append(_connection_json(row, access_token=raw_token))
    if credentials_changed:
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Unable to issue scoped mobile connection credentials.")
            return _error("Business connections could not be refreshed. Try again.", 500)
    pending = []
    if scoped_connection is None:
        pending_model = MobileUserBusinessJoinRequest if isinstance(identity, MobileUser) else MobileBusinessJoinRequest
        pending = pending_model.query.filter_by(**identity_filter, status="pending").all()
    visible_pending = {
        item["business_id"] for item in items if item["status"] == "active"
    }
    for row in pending:
        if row.organization is None:
            continue
        business_id = _business_public_id(row.organization)
        if business_id in visible_pending:
            continue
        modules = _enabled_organization_modules(row.organization_id)
        if not modules:
            continue
        items.append({
            "relationship_id": row.public_id,
            "business_id": business_id,
            "business_name": row.organization.name,
            "module": _module_wire_name(modules[0].name),
            "business_type": row.organization.business_type or "",
            "logo_url": row.organization.logo or None,
            "role": "customer",
            "status": "pending",
            "summary": "Waiting for the business to respond.",
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "last_accessed_at": None,
        })
    return jsonify({"items": items})


@mobile_api_bp.get("/connections/<string:relationship_id>")
@mobile_customer_token_required
def customer_connection_detail(relationship_id):
    """Return details for one active connection owned by the signed-in customer."""
    try:
        connection_id = int(relationship_id)
    except (TypeError, ValueError):
        return _error("Business connection not found.", 404)

    identity = _mobile_identity()
    connection = BusinessConnection.query.filter_by(
        id=connection_id,
        **_mobile_identity_filter(),
    ).first()
    scoped_connection = getattr(g, "mobile_connection", None)
    if (
        connection is None
        or (scoped_connection is not None and scoped_connection.id != connection.id)
        or connection.organization is None
        or connection.module is None
    ):
        return _error("Business connection not found.", 404)
    if is_property_connection(connection):
        available, changed = reconcile_property_connection(connection)
        if changed:
            try:
                db.session.commit()
            except SQLAlchemyError:
                db.session.rollback()
                current_app.logger.exception(
                    "Unable to synchronize a property business connection with its lease."
                )
                return _error("Property connection could not be refreshed. Try again.", 500)
        if not available:
            return _error("This property connection requires an active tenancy.", 404)
    elif connection.status != ConnectionStatus.ACTIVE:
        return _error("Business connection not found.", 404)

    tenant_identity = (
        {"mobile_user_id": identity.id}
        if isinstance(identity, MobileUser)
        else {"user_id": identity.id}
    )
    tenant = Tenant.query.filter_by(
        connection_id=connection.id,
        organization_id=connection.organization_id,
        **tenant_identity,
    ).first()

    property_record = None
    unit = None
    if tenant is not None:
        lease = active_lease_for_tenant(tenant)
        if lease is not None:
            property_record, unit = lease.property, lease.unit

    property_json = None
    if property_record is not None and property_record.organization_id == connection.organization_id:
        stored_images = property_record.images if isinstance(property_record.images, list) else []
        image_values = [property_record.viewing_image, property_record.image]
        image_values.extend(
            image.get("url") if isinstance(image, dict) else image
            for image in stored_images
        )
        images = list(dict.fromkeys(
            image.strip()
            for image in image_values
            if isinstance(image, str) and image.strip()
        ))
        property_json = {
            "id": property_record.id,
            "public_id": property_record.public_id or f"prop-{property_record.id}",
            "name": property_record.name,
            "property_type": property_record.property_type or "",
            "description": property_record.description or "",
            "address": property_record.address or "",
            "images": images,
            "unit_number": unit.unit_number if unit is not None else None,
            "unit_type": unit.unit_type if unit is not None else None,
        }

    return jsonify({
        **_connection_json(connection),
        "business": {
            "business_type": connection.organization.business_type or "",
            "logo_url": connection.organization.logo or None,
            "website": connection.organization.website or "",
            "city": connection.organization.city or "",
            "county": connection.organization.county or "",
            "country": connection.organization.country or "",
        },
        "property": property_json,
    })


def _customer_tenant_context(relationship_id):
    """Resolve an owned property connection to its active tenant and lease."""
    try:
        connection_id = int(relationship_id)
    except (TypeError, ValueError):
        return None, _error("Business connection not found.", 404)

    identity = _mobile_identity()
    connection = BusinessConnection.query.filter_by(
        id=connection_id,
        **_mobile_identity_filter(),
    ).first()
    scoped_connection = getattr(g, "mobile_connection", None)
    if (
        connection is None
        or (scoped_connection is not None and scoped_connection.id != connection.id)
        or connection.organization is None
        or connection.module is None
        or _module_wire_name(connection.module.name) != "property_management"
    ):
        return None, _error("Property connection not found.", 404)

    available, changed = reconcile_property_connection(connection)
    if changed:
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception(
                "Unable to synchronize a tenant service connection with its lease."
            )
            return None, _error("Property connection could not be refreshed. Try again.", 500)
    if not available:
        return None, _error("Property connection not found.", 404)

    tenant_identity = (
        {"mobile_user_id": identity.id}
        if isinstance(identity, MobileUser)
        else {"user_id": identity.id}
    )
    tenant = Tenant.query.filter_by(
        connection_id=connection.id,
        organization_id=connection.organization_id,
        **tenant_identity,
    ).first()
    if tenant is None or tenant.archived_at is not None:
        return None, _error("No active tenancy is linked to this property connection.", 404)

    lease = active_lease_for_tenant(tenant)
    if (
        lease is None
        or lease.property is None
        or lease.unit is None
        or lease.property.organization_id != connection.organization_id
        or lease.unit.property_id != lease.property_id
    ):
        return None, _error("No active tenancy is linked to this property connection.", 404)
    return {
        "identity": identity,
        "connection": connection,
        "tenant": tenant,
        "lease": lease,
        "property": lease.property,
        "unit": lease.unit,
    }, None


def _period_for_date(value, frequency):
    if frequency == "Daily":
        return value.isoformat()
    if frequency == "Weekly":
        week = value.isocalendar()
        return f"{week.year}-W{week.week:02d}"
    if frequency == "Quarterly":
        return f"Q{(value.month - 1) // 3 + 1} {value.year}"
    if frequency == "Annually":
        return str(value.year)
    return value.strftime("%B %Y")


def _property_expense_applies_to_unit(expense, unit):
    return _shared_expense_applies_to_unit(expense, unit)


def _tenant_payment_summary(lease, unit, property_record, *, as_of=None):
    """Calculate the current billing period using the property ledger rules."""
    today = as_of or date.today()
    if isinstance(today, datetime):
        today = today.date()
    frequency = lease.payment_frequency or "Monthly"
    period = _period_for_date(today, frequency)
    period_start, period_end = period_window(period, frequency, today)
    charge_multiplier = {"Daily": 12 / 365, "Weekly": 12 / 52, "Monthly": 1, "Quarterly": 3, "Annually": 12}.get(
        frequency, 1
    )
    snapshot = PropertyLeasePolicySnapshot.query.filter_by(lease_id=lease.id).first()
    configuration = snapshot.configuration_snapshot if snapshot and isinstance(snapshot.configuration_snapshot, dict) else {}
    rent_due = float(lease.rent or 0)
    start_date = lease.start_date or today
    if isinstance(start_date, datetime):
        start_date = start_date.date()
    if (
        snapshot
        and not configuration.get("legacy_terms_snapshot")
        and configuration.get("mid_month_rent", {}).get("normal_rent_starts", "next_period") == "next_period"
        and _period_for_date(start_date, frequency) == period
    ):
        rent_due = float(snapshot.first_month_rent_due or 0)
    due = rent_due + float(lease.service_charge or 0)
    allocated_expenses_due = 0.0
    active_leases = PropertyLease.query.filter(
        PropertyLease.property_id == property_record.id,
        PropertyLease.status.in_(("active", "expiring_soon")),
        PropertyLease.start_date < period_end,
        or_(PropertyLease.end_date.is_(None), PropertyLease.end_date >= period_start),
    ).all()
    expenses = PropertyExpense.query.filter(
        PropertyExpense.property_id == property_record.id,
        or_(PropertyExpense.unit_id == unit.id, PropertyExpense.unit_id.is_(None)),
    ).all()
    for expense in expenses:
        if not _property_expense_applies_to_unit(expense, unit):
            continue
        lease_count = max(expense_lease_count(
            expense,
            active_leases,
            lambda active_lease: active_lease.unit,
            period_start,
            period_end,
        ), 1)
        if not expense.recurring:
            if expense.expense_date and _period_for_date(expense.expense_date, frequency) == period:
                allocated_expenses_due += expense_amount_per_lease(expense, lease_count)
            continue
        allocated_expenses_due += expense_monthly_amount_per_lease(expense, lease_count) * charge_multiplier
    due += allocated_expenses_due

    late_policy = configuration.get("late_payment", {})
    schedule = configuration.get("rent_schedule", {})
    if frequency == "Daily":
        due_date = today
    elif frequency == "Weekly":
        monday = today - timedelta(days=today.weekday())
        due_date = monday + timedelta(days=int(schedule.get("due_weekday", 0)))
    elif frequency == "Quarterly":
        due_month = (today.month - 1) // 3 * 3 + 1
        due_date = date(today.year, due_month, min(int(schedule.get("due_day", lease.payment_due_day or 5)), monthrange(today.year, due_month)[1]))
    elif frequency == "Annually":
        due_month = int(schedule.get("due_month", 1))
        due_date = date(today.year, due_month, min(int(schedule.get("due_day", lease.payment_due_day or 5)), monthrange(today.year, due_month)[1]))
    else:
        due_day = min(int(schedule.get("due_day", lease.payment_due_day or 5)), monthrange(today.year, today.month)[1])
        due_date = date(today.year, today.month, due_day)
    grace_days = int(schedule.get("grace_period_days", lease.grace_period_days or 0))
    late_fee = 0.0
    if late_policy.get("enabled"):
        prior_fee = PropertyRentPayment.query.filter(
            PropertyRentPayment.lease_id == lease.id,
            PropertyRentPayment.period == period,
            or_(PropertyRentPayment.late_fee_amount > 0, PropertyRentPayment.late_fee_waived.is_(True)),
        ).all()
        if prior_fee:
            late_fee = 0.0 if any(row.late_fee_waived for row in prior_fee) else sum(
                float(row.late_fee_amount or 0) for row in prior_fee
            )
        elif today > due_date + timedelta(days=grace_days):
            value = float(late_policy.get("penalty_value", 0) or 0)
            late_fee = value if late_policy.get("penalty_mode") == "fixed" else rent_due * value / 100
            cap = float(late_policy.get("maximum_amount", 0) or 0)
            if cap > 0:
                late_fee = min(late_fee, cap)
            late_fee = round(max(late_fee, 0), 2)
    due += late_fee

    paid = db.session.query(db.func.sum(PropertyRentPayment.applied_amount)).filter(
        PropertyRentPayment.lease_id == lease.id,
        PropertyRentPayment.period == period,
    ).scalar() or 0
    credit = db.session.query(db.func.sum(
        PropertyRentPayment.credit_issued
        - PropertyRentPayment.credit_used
        - PropertyRentPayment.credit_refunded
    )).filter(PropertyRentPayment.lease_id == lease.id).scalar() or 0
    credit = max(credit, 0)
    deposit_due = float(snapshot.deposit_due if snapshot else lease.deposit or 0)
    deposit_paid = db.session.query(db.func.sum(PropertyRentPayment.applied_amount)).filter(
        PropertyRentPayment.lease_id == lease.id,
        PropertyRentPayment.payment_type == "deposit",
    ).scalar() or 0
    deposit_policy = configuration.get("deposit", {})
    deposit_due_date = lease.start_date or today
    if deposit_policy.get("due_timing") == "within_days":
        deposit_due_date += timedelta(days=int(deposit_policy.get("deadline_days", 0)))
    return {
        "period": period,
        "rent_due": round(rent_due, 2),
        "service_charge_due": round(float(lease.service_charge or 0), 2),
        "allocated_expenses_due": round(allocated_expenses_due, 2),
        "base_amount_due": round(due - late_fee, 2),
        "late_fee_due": round(late_fee, 2),
        "due_date": due_date.isoformat(),
        "amount_due": round(due, 2),
        "paid_for_period": round(paid, 2),
        "credit_balance": round(credit, 2),
        "remaining_due": round(max(due - paid - credit, 0), 2),
        "deposit_due": round(deposit_due, 2),
        "deposit_paid": round(float(deposit_paid), 2),
        "deposit_remaining": round(max(deposit_due - float(deposit_paid), 0), 2),
        "deposit_due_date": deposit_due_date.isoformat(),
        "partial_payments_allowed": bool(configuration.get("payment_rules", {}).get("partial_payments", True)),
        "overpayments_allowed": bool(configuration.get("payment_rules", {}).get("allow_overpayments", True)),
        "currency": "KES",
    }


def _property_policy_for_tenant(context):
    property_record = context["property"]
    lease = context["lease"]
    policy = PropertyPolicy.query.filter_by(property_id=property_record.id).first()
    snapshot = PropertyLeasePolicySnapshot.query.filter_by(lease_id=lease.id).first()
    current_configuration = (
        policy.configuration if policy and policy.is_configured and isinstance(policy.configuration, dict)
        else {}
    )
    lease_configuration = (
        snapshot.configuration_snapshot
        if snapshot
        and isinstance(snapshot.configuration_snapshot, dict)
        and snapshot.configuration_snapshot
        else current_configuration
    )
    stk_configuration = current_configuration.get("stk_push", {})
    if not isinstance(stk_configuration, dict):
        stk_configuration = {}
    mobile_configuration = current_configuration.get("mobile_app", {})
    if not isinstance(mobile_configuration, dict):
        mobile_configuration = {}
    configured_manual_methods = current_configuration.get("manual_methods", [])
    if not isinstance(configured_manual_methods, list):
        configured_manual_methods = []
    stk_provider_configuration = StkPushConfiguration.query.filter_by(
        property_id=property_record.id
    ).first()
    stk_credentials_configured = bool(
        stk_provider_configuration
        and stk_provider_configuration.shortcode
        and stk_provider_configuration.consumer_key_encrypted
        and stk_provider_configuration.consumer_secret_encrypted
        and stk_provider_configuration.passkey_encrypted
    )
    stk_is_configured = bool(
        stk_configuration.get("enabled")
        and stk_provider_configuration
        and stk_provider_configuration.enabled
        and stk_credentials_configured
    )
    stk_is_available = bool(
        stk_is_configured
        and encryption_available()
        and current_app.config.get("PUBLIC_BASE_URL")
        and current_app.config.get("DARAJA_CALLBACK_TOKEN")
    )
    manual_methods = []
    if (
        policy
        and policy.is_configured
        and mobile_configuration.get("show_manual_payment_instructions", True)
    ):
        manual_methods = [
            {key: value for key, value in method.items() if key != "enabled"}
            for method in configured_manual_methods
            if isinstance(method, dict) and method.get("enabled")
        ]
    deposit = lease_configuration.get("deposit", {})
    first_month = lease_configuration.get("mid_month_rent", {})
    first_rent = lease_configuration.get("first_month_rent", {})
    schedule = lease_configuration.get("rent_schedule", {})
    late = lease_configuration.get("late_payment", {})
    payment_rules = lease_configuration.get("payment_rules", {})
    adjustment = lease_configuration.get("rent_adjustment", {})
    lease_terms = lease_configuration.get("lease_terms", {})
    vacating = lease_configuration.get("vacating", {})
    maintenance = lease_configuration.get("maintenance", {})
    occupancy = lease_configuration.get("occupancy", {})
    arrears = lease_configuration.get("arrears", {})

    deposit_mode = deposit.get("mode", "none")
    deposit_rule = {
        "none": "No security deposit is required.",
        "one_month_rent": "The security deposit is one month of rent, in addition to move-in rent.",
        "rent_multiple": f"The security deposit is {deposit.get('rent_multiple', 1)} times monthly rent, in addition to move-in rent.",
        "percentage": f"The security deposit is {deposit.get('percentage', 0)}% of monthly rent, in addition to move-in rent.",
        "fixed_amount": f"The security deposit is a fixed KES {deposit.get('fixed_amount', 0):,.2f}, in addition to move-in rent.",
    }.get(deposit_mode, "The security deposit is defined in the signed lease.")
    if snapshot and snapshot.deposit_due is not None and deposit_mode != "none":
        deposit_rule += f" This lease deposit is KES {float(snapshot.deposit_due):,.2f}."
    deposit_timing = deposit.get("due_timing", "before_occupation")
    deposit_deadline = (
        "not applicable because no security deposit is required"
        if deposit_mode == "none"
        else "before occupation" if deposit_timing == "before_occupation"
        else f"within {deposit.get('deadline_days', 0)} days after lease start"
    )
    rent_timing = first_rent.get("due_timing", "before_occupation")
    rent_deadline = (
        "before occupation" if rent_timing == "before_occupation"
        else f"within {first_rent.get('deadline_days', 0)} days after lease start"
    )
    mid_month_labels = {
        "prorated_calendar_days": "prorated using the actual number of days in the month",
        "prorated_30_day": "prorated using a 30-day month",
        "full_month": "charged as a full month",
        "fixed_amount": f"a fixed KES {float(first_month.get('fixed_amount', 0) or 0):,.2f}",
        "no_rent": "not charged for the first month",
    }
    frequency = schedule.get("frequency", lease.payment_frequency or "Monthly")
    due_day = int(schedule.get("due_day", lease.payment_due_day or 5))
    weekday_names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    due_rule = {
        "Daily": "Rent is billed and due each day. ",
        "Weekly": f"Rent is billed weekly and due each {weekday_names[int(schedule.get('due_weekday', 0))]}. ",
        "Monthly": f"Rent is billed monthly and due on day {due_day} of each month. ",
        "Quarterly": f"Rent is billed quarterly and due on day {due_day} of the first month in each quarter. ",
        "Annually": f"Rent is billed annually and due on day {due_day} of {['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'][int(schedule.get('due_month', 1)) - 1]}. ",
    }.get(frequency, f"Rent is billed {frequency.lower()}. ")
    due_description = due_rule + f"The grace period is {int(schedule.get('grace_period_days', lease.grace_period_days or 0))} days."
    if late.get("enabled"):
        penalty_name = (
            f"KES {float(late.get('penalty_value', 0) or 0):,.2f}"
            if late.get("penalty_mode") == "fixed"
            else f"{float(late.get('penalty_value', 0) or 0):g}% of period rent"
        )
        late_description = f"A {penalty_name} penalty may apply after the due date and grace period; it is assessed once for each late period."
        if float(late.get("maximum_amount", 0) or 0) > 0:
            late_description += f" The cap is KES {float(late['maximum_amount']):,.2f}."
    else:
        late_description = "No late-payment penalty is configured."
    value_labels = {
        "structure": "the building structure", "major_systems": "major plumbing and electrical systems",
        "common_areas": "common areas", "cleanliness": "routine cleanliness",
        "minor_damage": "minor damage caused by occupants", "prompt_reporting": "prompt reporting of repair issues",
        "unpaid_rent": "unpaid rent", "damage_beyond_wear": "damage beyond normal wear",
        "unpaid_utilities": "unpaid utilities", "cleaning": "cleaning required at move-out",
    }
    landlord_duties = [value_labels.get(value, value) for value in maintenance.get("landlord_responsibilities", [])]
    tenant_duties = [value_labels.get(value, value) for value in maintenance.get("tenant_responsibilities", [])]
    deposit_refund_obligation = (
        "No security deposit is held, so there is no deposit refund due."
        if deposit_mode == "none"
        else "Any refundable balance is due within "
        + str(deposit.get("refund_within_days", 14))
        + " days after move-out, less only the listed deductions: "
        + (", ".join(value_labels.get(value, value) for value in deposit.get("deductions", [])) or "none")
        + "."
    )
    policy_summaries = [
        {"title": "Security deposit", "description": deposit_rule, "when": f"Payment is due {deposit_deadline}." if deposit_mode != "none" else "No deposit payment deadline applies.", "obligation": deposit_refund_obligation},
        {"title": "First month's rent", "description": "Move-in rent is " + mid_month_labels.get(first_month.get("mode", "prorated_30_day"), "calculated according to the lease") + ".", "when": f"Payment is due {rent_deadline}.", "obligation": ("The full move-in amount must be recorded before occupation." if first_rent.get("required_before_occupation") else "The payment deadline and amount are shown in the tenancy terms.")},
        {"title": "Rent schedule", "description": due_description, "when": "The due date is calculated for each billing period.", "obligation": "Your rent per period is shown in your tenancy details."},
        {"title": "Late payment", "description": late_description, "when": "After the configured grace period.", "obligation": "Pay by the stated due date to avoid a penalty."},
        {"title": "Rent adjustments", "description": (f"Adjustments are limited to {adjustment.get('maximum_adjustment', 0)} {adjustment.get('adjustment_mode', 'percentage')} with {adjustment.get('notice_period_days', 90)} days' notice, no more often than every {adjustment.get('minimum_interval_months', 12)} months." if adjustment.get("enabled") else "No rent adjustment is configured for renewal."), "when": "Only at renewal after required notice.", "obligation": "Any new amount must be communicated before it takes effect."},
        {"title": "Payments", "description": ("Partial payments are allowed." if payment_rules.get("partial_payments", True) else "Payment must cover the full amount due.") + (" Overpayments carry forward as credit." if payment_rules.get("overpayment_action", "carry") == "carry" else " Overpayments are recorded as refunds due.") if payment_rules.get("allow_overpayments", True) else "Overpayments are not accepted.", "when": "When rent is paid.", "obligation": "Check your payment balance and credit in the Payments service."},
        {"title": "Lease and renewal", "description": (f"The lease term is {lease_terms['duration_months']} months." if lease_terms.get("duration_months") else "The lease term is stated in your signed agreement."), "when": "From the lease start date.", "obligation": f"Termination notice: {lease_terms.get('termination_notice_days', lease.notice_period_days or 30)} days. " + ("Renewal is available subject to agreement." if lease_terms.get("renewal_allowed", True) else "Renewal is not available under this policy.")},
        {"title": "Moving out", "description": f"Give {vacating.get('notice_days', 30)} days' notice. " + ("A move-out inspection is required." if vacating.get("inspection_required", True) else "A move-out inspection is not required."), "when": "Before the intended move-out date.", "obligation": (f"Eligible deposit refunds are due within {deposit.get('refund_within_days', 14)} days after move-out, less: {', '.join(value_labels.get(value, value) for value in deposit.get('deductions', [])) or 'no listed deductions'}." if deposit_mode != "none" else "No deposit refund applies because no security deposit is held.")},
        {"title": "Maintenance", "description": "Management handles " + (", ".join(landlord_duties) or "no duties listed") + ".", "when": "During the tenancy.", "obligation": "Tenant responsibilities include " + (", ".join(tenant_duties) or "no additional duties listed") + ". Report repair issues promptly."},
        {"title": "Occupancy and use", "description": (f"Up to {occupancy['maximum_occupants']} occupants." if occupancy.get("maximum_occupants") else "No maximum occupant count is specified.") + (" Subletting is allowed." if occupancy.get("subletting_allowed") else " Subletting is not allowed."), "when": "Throughout the tenancy.", "obligation": "Permitted use: " + str(occupancy.get("property_use", "as_agreed")).replace("_", " ") + (". " + occupancy.get("use_restrictions", "") if occupancy.get("use_restrictions") else ".")},
        {"title": "Rent arrears", "description": f"The policy sets follow-up after {arrears.get('default_after_days', 30)} days in arrears using {str(arrears.get('follow_up', 'reminder_and_contact')).replace('_', ' ')}.", "when": "After rent remains unpaid past the configured period.", "obligation": "Contact property management promptly if you expect difficulty paying."},
    ]
    return {
        "lease_terms": {
            "first_month_rent_due": (
                float(snapshot.first_month_rent_due)
                if snapshot and not lease_configuration.get("legacy_terms_snapshot") else None
            ),
            "deposit_due": float(snapshot.deposit_due) if snapshot else None,
            "initial_total_due": (
                float(snapshot.initial_total_due)
                if snapshot and not lease_configuration.get("legacy_terms_snapshot") else None
            ),
            "deposit": lease_configuration.get("deposit", {}),
            "mid_month_rent": lease_configuration.get("mid_month_rent", {}),
            "first_month_rent": first_rent,
            "rent_schedule": schedule,
            "late_payment": late,
            "rent_adjustment": adjustment,
            "payment_rules": payment_rules,
            "lease_conditions": lease_terms,
            "vacating": vacating,
            "maintenance": maintenance,
            "occupancy": occupancy,
            "arrears": arrears,
        },
        "policy_summaries": policy_summaries,
        "payment_methods": manual_methods,
        "stk_push": {
            "configured": stk_is_configured,
            "available": stk_is_available,
            "message": (
                stk_configuration.get("message", "")
                if stk_configuration.get("enabled") else ""
            ),
        },
    }


@mobile_api_bp.get("/connections/<string:relationship_id>/tenancy")
@mobile_customer_token_required
def customer_tenancy(relationship_id):
    context, error = _customer_tenant_context(relationship_id)
    if error:
        return error
    tenant = context["tenant"]
    lease = context["lease"]
    property_record = context["property"]
    unit = context["unit"]
    return jsonify({
        "tenant": {
            "name": tenant.legal_name,
            "tenant_number": tenant.tenant_number,
            "email": tenant.email,
            "phone": tenant.phone,
        },
        "property": {
            "name": property_record.name,
            "address": property_record.address or "",
            "image_url": property_record.viewing_image or property_record.image,
        },
        "unit": {
            "unit_number": unit.unit_number,
            "unit_type": unit.unit_type,
            "building_name": unit.building.name if unit.building else None,
        },
        "lease": {
            "status": lease.status,
            "start_date": lease.start_date.isoformat() if lease.start_date else None,
            "end_date": lease.end_date.isoformat() if lease.end_date else None,
            "rent": float(lease.rent),
            "service_charge": float(lease.service_charge or 0),
            "payment_frequency": lease.payment_frequency,
            "payment_due_day": lease.payment_due_day,
            "grace_period_days": lease.grace_period_days,
            "notice_period_days": lease.notice_period_days,
        },
        "payment_summary": _tenant_payment_summary(lease, unit, property_record),
    })


@mobile_api_bp.get("/connections/<string:relationship_id>/policies")
@mobile_customer_token_required
def customer_property_policies(relationship_id):
    context, error = _customer_tenant_context(relationship_id)
    if error:
        return error
    return jsonify(_property_policy_for_tenant(context))


@mobile_api_bp.get("/connections/<string:relationship_id>/payments")
@mobile_customer_token_required
def customer_rent_payments(relationship_id):
    context, error = _customer_tenant_context(relationship_id)
    if error:
        return error
    include_history = request.args.get("include_history", "true").casefold() not in {
        "false", "0", "no"
    }
    limit = 20
    offset = 0
    if include_history:
        try:
            limit = int(request.args.get("limit", "20"))
            offset = int(request.args.get("offset", "0"))
        except (TypeError, ValueError):
            return _error("Payment limit and offset must be numeric.", 400)
        if not 1 <= limit <= 100 or not 0 <= offset <= 100000:
            return _error("Payment history pagination is outside the permitted range.", 400)

        query = PropertyRentPayment.query.filter_by(lease_id=context["lease"].id)
        month = request.args.get("month", "").strip()
        if month:
            try:
                month_start = date.fromisoformat(f"{month}-01")
            except ValueError:
                return _error("Month must use YYYY-MM format.", 400)
            if len(month) != 7:
                return _error("Month must use YYYY-MM format.", 400)
            if month_start.month == 12:
                if month_start.year >= 9999:
                    return _error("Month is outside the supported date range.", 400)
                next_month = date(month_start.year + 1, 1, 1)
            else:
                next_month = date(month_start.year, month_start.month + 1, 1)
            query = query.filter(
                PropertyRentPayment.payment_date >= month_start,
                PropertyRentPayment.payment_date < next_month,
            )

        total = query.count()
        rows = query.order_by(
            PropertyRentPayment.payment_date.desc(), PropertyRentPayment.id.desc()
        ).offset(offset).limit(limit).all()
    else:
        total = 0
        rows = []
    property_policy = _property_policy_for_tenant(context)
    return jsonify({
        "items": [
            {
                "payment_id": row.public_id,
                "date": row.payment_date.isoformat() if row.payment_date else None,
                "amount": float(row.amount),
                "applied_amount": float(row.applied_amount or 0),
                "credit_issued": float(row.credit_issued or 0),
                "credit_used": float(row.credit_used or 0),
                "credit_refunded": float(row.credit_refunded or 0),
                "payment_type": row.payment_type,
                "late_fee_amount": float(row.late_fee_amount or 0),
                "late_fee_waived": bool(row.late_fee_waived),
                "period": row.period,
                "method": row.method,
                "reference": row.reference,
                "status": "recorded",
                "currency": "KES",
            }
            for row in rows
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": include_history and offset + len(rows) < total,
        "summary": _tenant_payment_summary(
            context["lease"], context["unit"], context["property"]
        ),
        "payment_options": property_policy["payment_methods"],
        "stk_push": property_policy["stk_push"],
    })


@mobile_api_bp.post("/connections/<string:relationship_id>/payments/stk-push")
@mobile_customer_token_required
def initiate_customer_rent_stk_push(relationship_id):
    context, error = _customer_tenant_context(relationship_id)
    if error:
        return error
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit payment details as JSON.", 400)
    try:
        amount = Decimal(str(payload.get("amount", "")))
    except (InvalidOperation, TypeError, ValueError):
        return _error("Enter a valid payment amount.", 400)
    if not amount.is_finite() or amount <= 0 or amount > Decimal("10000000"):
        return _error("Payment amount must be between KES 0.01 and KES 10,000,000.", 400)
    phone_value = payload.get("phone_number", context["identity"].phone)
    phone_number = _normalize_mobile_phone(phone_value)
    if phone_number is None:
        return _error("Enter a valid phone number for the M-PESA prompt.", 400)
    policy = _property_policy_for_tenant(context)
    if not policy["stk_push"]["configured"]:
        return _error("M-PESA STK Push is not enabled for this property.", 409)
    if not policy["stk_push"]["available"]:
        return _error("This property's M-PESA setup is incomplete. Contact property management.", 503)
    if amount != amount.to_integral_value():
        return _error("M-PESA STK Push accepts whole-shilling amounts only.", 422)

    summary = _tenant_payment_summary(
        context["lease"], context["unit"], context["property"]
    )
    remaining = Decimal(str(summary["remaining_due"])).quantize(Decimal("0.01"))
    amount = amount.quantize(Decimal("0.01"))
    payment_rules = (
        (context["lease"].policy_snapshot.configuration_snapshot or {}).get("payment_rules", {})
        if context["lease"].policy_snapshot
        and isinstance(context["lease"].policy_snapshot.configuration_snapshot, dict)
        else {}
    )
    if not isinstance(payment_rules, dict):
        payment_rules = {}
    if payment_rules.get("partial_payments") is False and amount < remaining:
        return _error("This property's policy requires the full remaining rent balance.", 409)
    if amount > remaining and payment_rules.get("allow_overpayments") is False:
        return _error("This property's policy does not allow overpayments.", 409)
    if amount > remaining and payment_rules.get("overpayment_action") == "refund":
        return _error("Automated refunds are not configured. Pay only the remaining balance.", 409)

    provider_configuration = StkPushConfiguration.query.filter_by(
        property_id=context["property"].id,
        enabled=True,
    ).first()
    if provider_configuration is None:
        return _error("M-PESA STK Push is not enabled for this property.", 409)
    try:
        credentials = {
            "environment": provider_configuration.environment,
            "transaction_type": provider_configuration.transaction_type,
            "shortcode": provider_configuration.shortcode,
            "consumer_key": decrypt_secret(provider_configuration.consumer_key_encrypted),
            "consumer_secret": decrypt_secret(provider_configuration.consumer_secret_encrypted),
            "passkey": decrypt_secret(provider_configuration.passkey_encrypted),
        }
        attempt_id, result = stk_payments.start_attempt(
            relationship_id=context["connection"].id,
            customer_id=context["identity"].id,
            customer_type=("mobile_customer" if isinstance(context["identity"], MobileUser) else "workspace_user"),
            property_id=context["property"].id,
            lease_id=context["lease"].id,
            period=summary["period"],
            amount=amount,
            phone=phone_number,
            account_reference=context["lease"].public_id,
            credentials=credentials,
        )
    except DuplicatePending:
        return _error("An M-PESA request is already pending. Check your phone or wait before trying again.", 409)
    except (CredentialStorageUnavailable, ProviderUnavailable) as exc:
        current_app.logger.warning("Could not initiate property STK payment: %s", str(exc)[:180])
        return _error(str(exc), 503)
    return jsonify({
        "attempt_id": str(attempt_id),
        "status": "pending",
        "message": result["customer_message"],
        "currency": "KES",
    }), 202


@mobile_api_bp.get("/connections/<string:relationship_id>/payments/stk-push/<int:attempt_id>")
@mobile_customer_token_required
def customer_rent_stk_push_status(relationship_id, attempt_id):
    context, error = _customer_tenant_context(relationship_id)
    if error:
        return error
    attempt = StkPushAttempt.query.filter_by(
        id=attempt_id,
        relationship_id=context["connection"].id,
        customer_id=context["identity"].id,
        customer_type=("mobile_customer" if isinstance(context["identity"], MobileUser) else "workspace_user"),
        lease_id=context["lease"].id,
    ).first()
    if attempt is None:
        return _error("Payment request not found.", 404)
    return jsonify({
        "attempt_id": str(attempt.id),
        "status": attempt.status,
        "amount": float(attempt.amount),
        "currency": "KES",
        "message": (
            "Payment confirmed and recorded."
            if attempt.status == "posted"
            else "Payment confirmed by M-PESA and is being reconciled."
            if attempt.status == "paid_unposted"
            else attempt.result_desc or "Complete the M-PESA prompt on your phone."
        ),
        "receipt": attempt.mpesa_receipt if attempt.status == "posted" else None,
        "payment_id": attempt.posted_payment_id if attempt.status == "posted" else None,
        "created_at": attempt.created_at.isoformat() if attempt.created_at else None,
    })


@mobile_api_bp.route("/connections/<string:relationship_id>/maintenance", methods=["GET", "POST"])
@mobile_customer_token_required
def customer_maintenance_requests(relationship_id):
    context, error = _customer_tenant_context(relationship_id)
    if error:
        return error
    tenant = context["tenant"]
    lease = context["lease"]
    unit = context["unit"]
    property_record = context["property"]

    if request.method == "GET":
        try:
            limit = int(request.args.get("limit", "30"))
            offset = int(request.args.get("offset", "0"))
        except (TypeError, ValueError):
            return _error("Maintenance limit and offset must be numeric.", 400)
        if not 1 <= limit <= 100 or not 0 <= offset <= 100000:
            return _error("Maintenance history pagination is outside the permitted range.", 400)
        query = PropertyMaintenance.query.filter_by(
            property_id=property_record.id,
            unit_id=unit.id,
            tenant_id=tenant.id,
        )
        total = query.count()
        rows = query.order_by(
            PropertyMaintenance.reported_date.desc(), PropertyMaintenance.id.desc()
        ).offset(offset).limit(limit).all()
        return jsonify({
            "items": [
                {
                    "request_id": row.public_id,
                    "issue": row.issue,
                    "priority": row.priority,
                    "status": row.status,
                    "reported_date": row.reported_date.isoformat() if row.reported_date else None,
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                    "notes": row.notes or "",
                    "unit_number": unit.unit_number,
                }
                for row in rows
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
            "has_more": offset + len(rows) < total,
        })

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit a maintenance request as JSON.", 400)
    issue = payload.get("issue")
    if not isinstance(issue, str) or not issue.strip() or len(issue.strip()) > 4000:
        return _error("Describe the maintenance issue in 1 to 4000 characters.", 400)
    priority = payload.get("priority", "Medium")
    if priority not in {"Low", "Medium", "High", "Urgent"}:
        return _error("Choose a valid maintenance priority.", 400)

    public_id = None
    idempotency_key = request.headers.get("Idempotency-Key", "").strip()
    if idempotency_key:
        try:
            normalized_key = uuid.UUID(idempotency_key).hex
        except (AttributeError, TypeError, ValueError):
            return _error("Idempotency-Key must be a UUID.", 400)
        public_id = f"m-{tenant.id}-{normalized_key}"
        prior = PropertyMaintenance.query.filter_by(public_id=public_id).first()
        if prior is not None:
            if prior.tenant_id != tenant.id or prior.property_id != property_record.id or prior.unit_id != unit.id:
                return _error("This maintenance request key has already been used.", 409)
            return jsonify({
                "request_id": prior.public_id,
                "status": prior.status,
                "reported_date": prior.reported_date.isoformat() if prior.reported_date else None,
                "duplicate": True,
            }), 200
    if public_id is None:
        public_id = f"m-{tenant.id}-{secrets.token_hex(16)}"

    row = PropertyMaintenance(
        public_id=public_id,
        property_id=property_record.id,
        building_id=unit.building_id,
        unit_id=unit.id,
        tenant_id=tenant.id,
        issue=issue.strip(),
        priority=priority,
        status="reported",
        reported_date=date.today(),
    )
    db.session.add(row)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Mobile customer maintenance request could not be saved.")
        return _error("The maintenance request could not be saved. Try again.", 500)
    return jsonify({
        "request_id": row.public_id,
        "issue": row.issue,
        "priority": row.priority,
        "status": row.status,
        "reported_date": row.reported_date.isoformat(),
        "unit_number": unit.unit_number,
    }), 201


@mobile_api_bp.post("/connections/join")
def request_business_connection():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Enter a business ID to continue.", 400)
    name = payload.get("full_name")
    legacy_mobile_user, legacy_workspace_user = _optional_mobile_identity()
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 150:
        name = (
            legacy_mobile_user.full_name if legacy_mobile_user
            else legacy_workspace_user.name if legacy_workspace_user
            else None
        )
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 150:
        return _error("Enter your full name to request a connection.", 400)
    name = name.strip()
    raw_phone = payload.get("phone")
    phone = None
    if raw_phone not in (None, ""):
        phone = _normalize_mobile_phone(raw_phone)
        if phone is None:
            return _error("Enter a valid contact phone number or leave it blank.", 400)
    raw_email = payload.get("email")
    email = None
    if raw_email not in (None, ""):
        if (
            not isinstance(raw_email, str)
            or len(raw_email.strip()) > 120
            or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", raw_email.strip())
        ):
            return _error("Enter a valid contact email or leave it blank.", 400)
        email = raw_email.strip().casefold()
    client_ip = request.remote_addr or "unknown"
    if _mobile_rate_limited(("connection-request-ip", client_ip), limit=20, window_seconds=3600):
        return _error("Too many connection requests. Try again later.", 429)
    organization_id = _business_id_number(payload.get("business_id"))
    organization = _active_organization(organization_id) if organization_id else None
    if organization is None:
        return _error("That business ID does not exist or is unavailable.", 404)
    modules = _enabled_organization_modules(organization.id)
    if not modules:
        return _error("This business is not accepting mobile connections right now.", 409)
    if all((module.name or "").strip().casefold() == "property management" for module in modules):
        return _error(
            "Property connections require an active tenancy. Ask the property for an invitation code.",
            409,
        )
    # This is a contact record for the business request, not a login account:
    # no global token, password, OTP, or account recovery is created.
    user = legacy_mobile_user
    if user is None:
        user = MobileUser(
            full_name=name,
            email=None,
            phone=None,
            email_verified=False,
            phone_verified=False,
            status="active",
        )
        db.session.add(user)
        db.session.flush()
    row = MobileUserBusinessJoinRequest(
        public_id=f"join-{secrets.token_hex(12)}",
        mobile_user_id=user.id,
        organization_id=organization.id,
        status="pending",
    )
    db.session.add(row)
    message = f"{name} requested to connect through the UOMS mobile app."
    _add_workspace_notification(
        organization.id,
        "mobile.connection_requested",
        message,
        details={
            "request_id": row.public_id,
            "customer_name": name,
            "customer_phone": phone or "",
            "customer_email": email or "",
        },
    )
    request_token = _token_serializer().dumps({
        "sub": user.id,
        "identity_type": "mobile_join_request",
        "request_id": row.public_id,
    })
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save a mobile business connection request.")
        return _error("Your connection request could not be sent. Try again.", 500)
    return jsonify({
        "relationship_id": row.public_id,
        "business_id": _business_public_id(organization),
        "business_name": organization.name,
        "module": _module_wire_name(modules[0].name),
        "role": "customer",
        "status": "pending",
        "summary": "Your request is waiting for the business.",
        "request_token": request_token,
    }), 201


@mobile_api_bp.get("/connections/requests/<string:request_public_id>")
def customer_connection_request_status(request_public_id):
    """Poll a join decision using the request-only capability returned on submit."""
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.casefold() != "bearer" or not token.strip():
        return _error("A request access token is required.", 401)
    try:
        payload = _token_serializer().loads(
            token.strip(), max_age=ACCESS_TOKEN_TTL_SECONDS
        )
        if not isinstance(payload, dict) or payload.get("identity_type") != "mobile_join_request":
            return _error("The request access token is invalid.", 401)
        mobile_user_id = int(payload.get("sub"))
    except SignatureExpired:
        return _error("The request access token has expired. Submit a new request.", 401)
    except (BadSignature, TypeError, ValueError):
        return _error("The request access token is invalid.", 401)
    if payload.get("request_id") != request_public_id:
        return _error("Connection request not found.", 404)
    row = MobileUserBusinessJoinRequest.query.filter_by(
        public_id=request_public_id,
        mobile_user_id=mobile_user_id,
    ).first()
    if row is None:
        return _error("Connection request not found.", 404)
    if row.status == "declined":
        return jsonify({"status": "declined", "message": row.decision_message or "The business declined your request."})
    if row.status != "accepted":
        return jsonify({"status": "pending", "message": "Your request is waiting for the business."})

    connections = BusinessConnection.query.filter_by(
        organization_id=row.organization_id,
        mobile_user_id=row.mobile_user_id,
        status=ConnectionStatus.ACTIVE,
    ).order_by(BusinessConnection.id.asc()).all()
    connections, error = _reconcile_mobile_connections(
        connections, hide_ended_property_connections=True
    )
    if error:
        return error
    if not connections:
        return jsonify({
            "status": "pending",
            "message": "The business approved your request. A service connection will appear when it is ready.",
        })
    connection = connections[0]
    access_token = _new_connection_access_token(connection)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to issue a connection-scoped mobile credential.")
        return _error("The business connection could not be opened. Try again.", 500)
    return jsonify({
        "status": "accepted",
        "message": row.decision_message or "Your connection was approved.",
        "connection": _connection_json(connection, access_token=access_token),
    })


@mobile_api_bp.post("/invitations/accept")
def accept_customer_invitation():
    payload = request.get_json(silent=True)
    code = payload.get("code") if isinstance(payload, dict) else None
    if not isinstance(code, str) or not 4 <= len(code.strip()) <= 100:
        return _error("Enter a valid invitation code.", 400)
    tenant = Tenant.query.filter(
        db.func.lower(Tenant.invitation_code) == code.strip().casefold()
    ).first()
    if tenant is None:
        return _error("That invitation code is not valid.", 404)
    if active_lease_for_tenant(tenant) is None:
        return _error(
            "A property connection is available after your active lease starts.",
            409,
        )
    if tenant.user_id is not None and tenant.mobile_user_id is None:
        return _error("This invitation is already linked to another account.", 409)
    organization = _active_organization(tenant.organization_id)
    module = Module.query.filter_by(name="Property Management", status=ModuleStatus.ACTIVE).first()
    if (
        organization is None
        or module is None
        or module not in _enabled_organization_modules(organization.id)
    ):
        return _error("This business invitation is no longer available.", 410)

    user = db.session.get(MobileUser, tenant.mobile_user_id) if tenant.mobile_user_id else None
    if user is not None and user.status != "active":
        return _error("This invitation is linked to an unavailable customer record.", 409)
    if user is None:
        full_name = payload.get("full_name") if isinstance(payload, dict) else None
        if not isinstance(full_name, str) or len(full_name.strip()) < 2:
            full_name = tenant.legal_name
        user = MobileUser(
            full_name=full_name.strip()[:150], email=None, phone=None,
            email_verified=False, phone_verified=False, status="active",
        )
        db.session.add(user)
        db.session.flush()

    connection = db.session.get(BusinessConnection, tenant.connection_id) if tenant.connection_id else None
    if connection is not None and (
        connection.organization_id != organization.id or connection.module_id != module.id
    ):
        return _error("This invitation is not linked to the expected business.", 409)
    if connection is not None and connection.mobile_user_id not in (None, user.id):
        return _error("This invitation has already been accepted by another customer.", 409)
    if connection is not None and connection.user_id is not None:
        return _error("This invitation is already linked to another account.", 409)
    if connection is None:
        connection = BusinessConnection(
            organization_id=organization.id,
            module_id=module.id,
            relationship_type="tenant",
            status=ConnectionStatus.ACTIVE,
            user_id=None,
            mobile_user_id=user.id,
        )
        db.session.add(connection)
        db.session.flush()
        tenant.connection_id = connection.id
    else:
        connection.user_id = None
        connection.mobile_user_id = user.id
        connection.status = ConnectionStatus.ACTIVE
        connection.relationship_type = "tenant"
    tenant.mobile_user_id = user.id
    access_token = _new_connection_access_token(connection)
    identity_name = _identity_name(user)
    _add_workspace_notification(
        organization.id,
        "mobile.invitation_accepted",
        f"{identity_name} accepted a mobile invitation for {tenant.tenant_number}.",
        actor_user_id=None,
        details={"tenant_id": tenant.public_id or tenant.id, "connection_id": connection.id},
    )
    _add_mobile_notification(
        user,
        "Business connected",
        f"You joined {organization.name}.",
        notification_type="invitation",
        details={"business_id": _business_public_id(organization)},
    )
    # The invitation is a one-time bearer credential; rotate it after claiming.
    tenant.invitation_code = secrets.token_urlsafe(24)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to accept a mobile business invitation.")
        return _error("The invitation could not be accepted. Try again.", 500)
    return jsonify(_connection_json(connection, access_token=access_token)), 201


@mobile_api_bp.get("/notifications")
@mobile_customer_token_required
def customer_notifications():
    try:
        limit = max(1, min(100, int(request.args.get("limit", "50"))))
    except (TypeError, ValueError):
        return _error("Notification limit must be numeric.", 400)
    identity = _mobile_identity()
    notification_model = MobileUserNotification if isinstance(identity, MobileUser) else MobileCustomerNotification
    rows = notification_model.query.filter_by(
        **_mobile_identity_filter()
    ).order_by(notification_model.created_at.desc(), notification_model.id.desc()).limit(
        min(limit * 5, 500)
    ).all()
    scoped_connection = getattr(g, "mobile_connection", None)
    if scoped_connection is not None:
        rows = [row for row in rows if _notification_matches_connection(row, scoped_connection)]
    rows = rows[:limit]
    return jsonify({"items": [{
        "notification_id": row.id,
        "title": row.title,
        "body": row.body,
        "type": row.notification_type,
        "created_at": _isoformat(row.created_at),
        "read": row.read_at is not None,
        "data": row.details or {},
    } for row in rows]})


@mobile_api_bp.post("/notifications/read")
@mobile_customer_token_required
def mark_customer_notifications_read():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit notification IDs as JSON.", 400)
    identity = _mobile_identity()
    notification_model = MobileUserNotification if isinstance(identity, MobileUser) else MobileCustomerNotification
    query = notification_model.query.filter_by(**_mobile_identity_filter())
    scoped_connection = getattr(g, "mobile_connection", None)
    if scoped_connection is not None:
        candidates = query.order_by(notification_model.id.desc()).limit(500).all()
        allowed_ids = [
            row.id for row in candidates
            if _notification_matches_connection(row, scoped_connection)
        ]
        query = query.filter(notification_model.id.in_(allowed_ids or [-1]))
    if payload.get("all") is True:
        query.filter(notification_model.read_at.is_(None)).update(
            {notification_model.read_at: datetime.utcnow()},
            synchronize_session=False,
        )
    else:
        ids = payload.get("ids")
        if not isinstance(ids, list) or len(ids) > 100:
            return _error("Submit a list of notification IDs.", 400)
        numeric_ids = [int(value) for value in ids if str(value).isdigit()]
        if numeric_ids:
            query.filter(notification_model.id.in_(numeric_ids)).update(
                {notification_model.read_at: datetime.utcnow()},
                synchronize_session=False,
            )
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Notification status could not be saved.", 500)
    return jsonify({"status": "ok"})


@mobile_api_bp.post("/auth/login")
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit login credentials as JSON.", 400)
    email = data.get("email")
    password = data.get("password")
    if not isinstance(email, str) or not isinstance(password, str):
        return _error("A valid email address and password are required.", 400)

    user = User.query.filter_by(email=email.strip().lower()).first()
    if (
        user is None
        or user.account_status != AccountStatus.ACTIVE
        or user.organization is None
        or user.organization.status != OrganizationStatus.ACTIVE
        or not check_password_hash(user.password_hash, password)
    ):
        return _error("The email or password is invalid.", 401)

    user.last_login = datetime.utcnow()
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Mobile sign-in failed while recording login.")
        return _error("Unable to complete sign-in.", 500)

    token = _token_serializer().dumps({"sub": user.id})
    return jsonify(
        {
            "token_type": "Bearer",
            "access_token": token,
            "expires_in": ACCESS_TOKEN_TTL_SECONDS,
        }
    )


@mobile_api_bp.get("/me")
@mobile_customer_token_required
def current_profile():
    user = _mobile_identity()
    if isinstance(user, MobileUser):
        scoped_connection = getattr(g, "mobile_connection", None)
        connections = (
            [scoped_connection]
            if scoped_connection is not None
            else BusinessConnection.query.filter_by(mobile_user_id=user.id).all()
        )
        connections, error = _reconcile_mobile_connections(connections, hide_ended_property_connections=True)
        if error:
            return error
        return jsonify({
            "user": {
                **_mobile_user_json(user),
                "permissions": [],
                "capabilities": {
                    "nearby.read": True,
                    "messages.read": True,
                    "messages.send": True,
                    "qr.resolve": False,
                    "qr.join": False,
                    "payments.read": False,
                    "payments.create": False,
                },
            },
            "organization": None,
            "business_connections": [
                {
                    "organization_id": connection.organization_id,
                    "organization": connection.organization.name,
                    "module_id": connection.module_id,
                    "relationship_type": connection.relationship_type,
                    "status": getattr(connection.status, "value", connection.status),
                }
                for connection in connections
                if connection.organization is not None
            ],
        })
    permissions = workspace_permission_codes(user)
    capabilities = {
        "nearby.read": has_any_workspace_permission(
            user, ("dashboard.view", "property.view", "retail.view", "construction.view", "hospitality.view")
        ),
        "messages.read": has_workspace_permission(user, "messages.view"),
        "messages.send": has_workspace_permission(user, "messages.send"),
        "qr.resolve": has_any_workspace_permission(
            user, ("customers.create", "finance.view", "finance.create")
        ),
        "qr.join": has_workspace_permission(user, "customers.create"),
        "payments.read": has_workspace_permission(user, "finance.view"),
        "payments.create": has_workspace_permission(user, "finance.create"),
    }
    connections = BusinessConnection.query.filter_by(user_id=user.id).all()
    connections, error = _reconcile_mobile_connections(
        connections, hide_ended_property_connections=True
    )
    if error:
        return error
    return jsonify(
        {
            "user": {
                "user_id": str(user.id),
                "full_name": user.name,
                "email": user.email,
                "phone": user.phone or "",
                "profile_image_url": user.profile_photo,
                "additional_phones": [],
                "permissions": permissions,
                "capabilities": capabilities,
            },
            "organization": {"id": user.organization.id, "name": user.organization.name},
            "business_connections": [
                {
                    "organization_id": connection.organization_id,
                    "organization": connection.organization.name,
                    "module_id": connection.module_id,
                    "relationship_type": connection.relationship_type,
                    "status": getattr(connection.status, "value", connection.status),
                }
                for connection in connections
                if connection.organization is not None
            ],
        }
    )


@mobile_api_bp.patch("/me")
@mobile_customer_token_required
def update_mobile_profile():
    identity = _mobile_identity()
    if not isinstance(identity, MobileUser):
        return _error("Profile editing is available for mobile customer accounts.", 403)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit profile changes as JSON.", 400)
    if "full_name" in payload:
        full_name = payload.get("full_name")
        if not isinstance(full_name, str) or not 2 <= len(full_name.strip()) <= 150:
            return _error("Enter your full name.", 400)
        identity.full_name = full_name.strip()
    if "email" in payload:
        email = payload.get("email")
        if email is not None and email != "":
            if (
                not isinstance(email, str)
                or len(email.strip()) > 120
                or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email.strip())
            ):
                return _error("Enter a valid email address.", 400)
            email = email.strip().casefold()
            existing = MobileUser.query.filter(
                db.func.lower(MobileUser.email) == email,
                MobileUser.id != identity.id,
            ).first()
            if existing is not None:
                return _error("This email address is already used by a mobile account.", 409)
            identity.email = email
    if "phone" in payload:
        raw_phone = payload.get("phone")
        phone = None if raw_phone in (None, "") else _normalize_mobile_phone(raw_phone)
        if raw_phone not in (None, "") and phone is None:
            return _error("Enter a valid contact phone number or leave it blank.", 400)
        if phone is not None:
            matches = MobileUser.query.filter(
                MobileUser.phone.in_(_phone_lookup_variants(phone)),
                MobileUser.id != identity.id,
            ).all()
            if any(_normalize_mobile_phone(row.phone) == phone for row in matches):
                return _error("This phone number is already used by a mobile customer.", 409)
            phone_owner = MobileUserPhone.query.filter_by(phone=phone).first()
            if phone_owner is not None and phone_owner.mobile_user_id != identity.id:
                return _error("This phone number is already used by a mobile customer.", 409)
            if phone_owner is not None:
                db.session.delete(phone_owner)
        identity.phone = phone
        identity.phone_verified = False
    identity.updated_at = datetime.utcnow()
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _error("That profile could not be saved because its email is already in use.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save the mobile customer profile.")
        return _error("Your profile could not be saved. Please try again.", 500)
    return jsonify(_mobile_user_json(identity))


@mobile_api_bp.post("/me/phones")
@mobile_customer_token_required
def add_mobile_phone():
    identity = _mobile_identity()
    if not isinstance(identity, MobileUser):
        return _error("Additional phone numbers are available for mobile customer accounts.", 403)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit a phone number as JSON.", 400)
    phone = _normalize_mobile_phone(payload.get("phone"))
    if phone is None:
        return _error("Enter a valid phone number.", 400)
    primary_matches = MobileUser.query.filter(
        MobileUser.phone.in_(_phone_lookup_variants(phone))
    ).all()
    if any(_normalize_mobile_phone(row.phone) == phone for row in primary_matches):
        return _error("This is already a primary mobile account number.", 409)
    if MobileUserPhone.query.filter_by(phone=phone).first() is not None:
        return _error("This phone number is already used by a mobile account.", 409)
    phone_record = MobileUserPhone(mobile_user_id=identity.id, phone=phone)
    db.session.add(phone_record)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _error("This phone number is already used by a mobile account.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save a customer's additional phone number.")
        return _error("The phone number could not be saved. Please try again.", 500)
    return jsonify(_mobile_user_json(identity))


@mobile_api_bp.delete("/me/phones/<int:phone_id>")
@mobile_customer_token_required
def remove_mobile_phone(phone_id):
    identity = _mobile_identity()
    if not isinstance(identity, MobileUser):
        return _error("Additional phone numbers are available for mobile customer accounts.", 403)
    phone_record = MobileUserPhone.query.filter_by(
        id=phone_id,
        mobile_user_id=identity.id,
    ).first()
    if phone_record is None:
        return _error("Phone number not found.", 404)
    db.session.delete(phone_record)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to remove a customer's additional phone number.")
        return _error("The phone number could not be removed. Please try again.", 500)
    return jsonify(_mobile_user_json(identity))


@mobile_api_bp.post("/devices")
@mobile_customer_token_required
def register_mobile_device():
    identity = _mobile_identity()
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit device registration details as JSON.", 400)
    token = payload.get("token")
    platform = payload.get("platform")
    if not isinstance(token, str) or not 20 <= len(token.strip()) <= 4096:
        return _error("A valid notification device token is required.", 400)
    if platform not in {"android", "ios"}:
        return _error("Device platform must be android or ios.", 400)
    token = token.strip()
    owner = (
        {"mobile_user_id": identity.id, "user_id": None}
        if isinstance(identity, MobileUser)
        else {"mobile_user_id": None, "user_id": identity.id}
    )
    device = MobileUserDevice.query.filter_by(token=token).first()
    if device is None:
        device = MobileUserDevice(token=token, **owner)
        db.session.add(device)
    else:
        device.mobile_user_id = owner["mobile_user_id"]
        device.user_id = owner["user_id"]
    device.platform = platform
    device.updated_at = datetime.utcnow()
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to register a mobile notification device.")
        return _error("Notification settings could not be saved. Please try again.", 500)
    return jsonify({"status": "registered"})


@mobile_api_bp.post("/devices/unregister")
@mobile_customer_token_required
def unregister_mobile_device():
    identity = _mobile_identity()
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("token"), str):
        return _error("Submit the notification device token as JSON.", 400)
    owner_filter = (
        {"mobile_user_id": identity.id}
        if isinstance(identity, MobileUser)
        else {"user_id": identity.id}
    )
    device = MobileUserDevice.query.filter_by(
        token=payload["token"].strip(), **owner_filter
    ).first()
    if device is not None:
        db.session.delete(device)
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            return _error("Notification settings could not be saved. Please try again.", 500)
    return jsonify({"status": "unregistered"})


@mobile_api_bp.get("/nearby/filters")
def nearby_filters():
    """Return supported nearby-search filters without requiring a GPS fix."""
    minimum_rent, maximum_rent = _customer_available_units_query().with_entities(
        db.func.min(PropertyUnit.rent), db.func.max(PropertyUnit.rent)
    ).one()
    return jsonify(
        {
            "max_distance_km": 10,
            "default_distance_km": 10,
            "distance_options_km": [1, 3, 5, 10],
            "rent_range": {
                "min": float(minimum_rent) if minimum_rent is not None else None,
                "max": float(maximum_rent) if maximum_rent is not None else None,
                "currency": "KES",
            },
            "unit_types": UNIT_TYPES,
            "sort_options": [
                {"value": "distance", "label": "Nearest"},
                {"value": "rent_asc", "label": "Starting rent: low to high"},
                {"value": "rent_desc", "label": "Starting rent: high to low"},
            ],
        }
    )


@mobile_api_bp.get("/nearby")
def nearby():
    """Search customer-visible properties near the supplied GPS coordinates.

    This read-only discovery endpoint is public for the customer app. Results
    are limited to active properties belonging to active organizations with
    an active Property Management subscription; staff permissions and business
    connections do not apply to customer browsing.
    """
    current_app.logger.debug("Nearby search request received.")
    try:
        latitude = float(request.args.get("lat", ""))
        longitude = float(request.args.get("lon", ""))
        radius_km = float(request.args.get("radius_km", "10"))
        limit = int(request.args.get("limit", "50"))
        rent_min = _optional_nearby_rent("rent_min")
        rent_max = _optional_nearby_rent("rent_max")
    except (TypeError, ValueError):
        return _error("Nearby search parameters must be numeric.", 400)
    if (
        not math.isfinite(latitude)
        or not math.isfinite(longitude)
        or not math.isfinite(radius_km)
        or not -90 <= latitude <= 90
        or not -180 <= longitude <= 180
        or not 0 < radius_km <= 10
        or not 1 <= limit <= 100
        or (rent_min is not None and rent_min < 0)
        or (rent_max is not None and rent_max < 0)
        or (rent_min is not None and rent_max is not None and rent_min > rent_max)
    ):
        return _error("Nearby search parameters are outside the permitted range.", 400)

    sort_by = request.args.get("sort_by", "distance").strip().lower()
    if sort_by not in {"distance", "rent_asc", "rent_desc"}:
        return _error("Unsupported nearby search sort order.", 400)

    unit_types = list(
        dict.fromkeys(
            value.strip()
            for value in request.args.get("unit_types", "").split(",")
            if value.strip()
        )
    )
    allowed_unit_types = {value.casefold() for value in UNIT_TYPES}
    if any(value.casefold() not in allowed_unit_types for value in unit_types):
        return _error("One or more selected unit types are not supported.", 400)

    search_text = request.args.get("q", "").strip()
    if len(search_text) > 100:
        return _error("Search text is too long.", 400)

    current_app.logger.info(
        "Customer nearby search GPS coordinates: latitude=%s longitude=%s",
        latitude,
        longitude,
    )

    property_query = _customer_visible_properties_query().filter(
        Property.latitude.isnot(None), Property.longitude.isnot(None)
    )
    if search_text:
        pattern = f"%{search_text}%"
        property_query = property_query.filter(
            or_(
                Property.name.ilike(pattern),
                Property.address.ilike(pattern),
                Organization.name.ilike(pattern),
            )
        )
    properties = property_query.limit(5000).all()
    candidates = []
    for prop in properties:
        try:
            property_latitude = float(prop.latitude)
            property_longitude = float(prop.longitude)
        except (TypeError, ValueError, OverflowError):
            continue
        if (
            not math.isfinite(property_latitude)
            or not math.isfinite(property_longitude)
            or not -90 <= property_latitude <= 90
            or not -180 <= property_longitude <= 180
        ):
            continue
        haversine = (
            math.sin(math.radians(property_latitude - latitude) / 2) ** 2
            + math.cos(math.radians(latitude))
            * math.cos(math.radians(property_latitude))
            * math.sin(math.radians(property_longitude - longitude) / 2) ** 2
        )
        # Floating-point rounding can put this fraction just outside [0, 1].
        haversine = min(1.0, max(0.0, haversine))
        distance = 6371 * 2 * math.asin(math.sqrt(haversine))
        if distance <= radius_km:
            candidates.append((prop, round(distance, 3)))

    candidate_ids = [prop.id for prop, _distance in candidates]
    rent_by_property = {}
    if candidate_ids:
        unit_query = _customer_available_units_query(candidate_ids)
        if unit_types:
            unit_query = unit_query.filter(
                db.func.lower(PropertyUnit.unit_type).in_(
                    [value.casefold() for value in unit_types]
                )
            )
        if rent_min is not None:
            unit_query = unit_query.filter(PropertyUnit.rent >= rent_min)
        if rent_max is not None:
            unit_query = unit_query.filter(PropertyUnit.rent <= rent_max)
        unit_ranges = unit_query.with_entities(
            PropertyUnit.property_id,
            db.func.min(PropertyUnit.rent),
            db.func.max(PropertyUnit.rent),
        ).group_by(PropertyUnit.property_id).all()
        rent_by_property = {
            property_id: (float(minimum), float(maximum))
            for property_id, minimum, maximum in unit_ranges
        }

    has_unit_filters = bool(unit_types) or rent_min is not None or rent_max is not None
    results = []
    for prop, distance in candidates:
        rent_range = rent_by_property.get(prop.id)
        if has_unit_filters and rent_range is None:
            continue
        results.append(
            {
                "type": "property",
                "id": prop.id,
                "organization_id": prop.organization_id,
                "organization": prop.organization.name,
                "name": prop.name,
                "address": prop.address or "",
                "latitude": prop.latitude,
                "longitude": prop.longitude,
                "distance_km": distance,
                "rent_min": rent_range[0] if rent_range else None,
                "rent_max": rent_range[1] if rent_range else None,
                "rent_currency": "KES",
            }
        )

    if sort_by == "rent_asc":
        results.sort(
            key=lambda item: (
                item["rent_min"] is None,
                item["rent_min"] if item["rent_min"] is not None else math.inf,
                item["distance_km"],
            )
        )
    elif sort_by == "rent_desc":
        results.sort(
            key=lambda item: (
                item["rent_min"] is None,
                -(item["rent_min"] or 0),
                item["distance_km"],
            )
        )
    else:
        results.sort(key=lambda item: item["distance_km"])
    return jsonify({"items": results[:limit]})


def _optional_nearby_rent(name):
    raw_value = request.args.get(name, "").strip()
    if not raw_value:
        return None
    value = float(raw_value)
    if not math.isfinite(value):
        raise ValueError(name)
    return value


@mobile_api_bp.get("/properties/<int:property_id>")
def customer_property_detail(property_id):
    """Return public rental details and live vacancy summaries for one property."""
    prop = _customer_visible_properties_query().filter(Property.id == property_id).first()
    if prop is None:
        return _error("Rental property not found.", 404)

    unit_query = _available_customer_units_query(prop.id)
    rent_min, rent_max = unit_query.with_entities(
        db.func.min(PropertyUnit.rent), db.func.max(PropertyUnit.rent)
    ).first()
    unit_groups = (
        unit_query.with_entities(
            PropertyUnit.unit_type,
            PropertyUnit.bedrooms,
            db.func.count(PropertyUnit.id),
            db.func.min(PropertyUnit.rent),
            db.func.max(PropertyUnit.rent),
        )
        .group_by(PropertyUnit.unit_type, PropertyUnit.bedrooms)
        .order_by(PropertyUnit.bedrooms, PropertyUnit.unit_type)
        .all()
    )
    available_count = sum(group[2] for group in unit_groups)

    stored_images = prop.images if isinstance(prop.images, list) else []
    image_values = [prop.viewing_image, prop.image]
    image_values.extend(
        image.get("url") if isinstance(image, dict) else image
        for image in stored_images
    )
    images = list(dict.fromkeys(
        image.strip()
        for image in image_values
        if isinstance(image, str) and image.strip()
    ))
    return jsonify({
        "property": {
            "id": prop.id,
            "public_id": prop.public_id or f"prop-{prop.id}",
            "organization_id": prop.organization_id,
            "organization": prop.organization.name,
            "name": prop.name,
            "description": prop.description or "",
            "address": prop.address or "",
            "property_type": prop.property_type or "",
            "images": images,
            "latitude": prop.latitude,
            "longitude": prop.longitude,
            "rent_range": {
                "min": float(rent_min) if rent_min is not None else None,
                "max": float(rent_max) if rent_max is not None else None,
                "currency": "KES",
            },
            "available_units_count": available_count,
            "unit_types": [
                {
                    "unit_type": group[0],
                    "bedrooms": group[1],
                    "available_count": group[2],
                    "rent_min": float(group[3]) if group[3] is not None else None,
                    "rent_max": float(group[4]) if group[4] is not None else None,
                }
                for group in unit_groups
            ],
        }
    })


@mobile_api_bp.get("/properties/<int:property_id>/units")
def customer_vacant_units(property_id):
    """Fetch currently vacant units; the response contains no tenant data."""
    prop = _customer_visible_properties_query().filter(Property.id == property_id).first()
    if prop is None:
        return _error("Rental property not found.", 404)

    try:
        limit = int(request.args.get("limit", "100"))
        offset = int(request.args.get("offset", "0"))
    except (TypeError, ValueError):
        return _error("Unit limit and offset must be numeric.", 400)
    if not 1 <= limit <= 200 or not 0 <= offset <= 10000:
        return _error("Unit pagination is outside the permitted range.", 400)

    units = _available_customer_units_query(prop.id)
    unit_type = request.args.get("unit_type", "").strip()
    if unit_type:
        if len(unit_type) > 80:
            return _error("Unit type is too long.", 400)
        units = units.filter(db.func.lower(PropertyUnit.unit_type) == unit_type.casefold())

    total = units.count()
    rows = units.order_by(PropertyUnit.rent, PropertyUnit.id).offset(offset).limit(limit).all()
    return jsonify({
        "items": [
            {
                "id": unit.public_id or f"unit-{unit.id}",
                "property_id": prop.id,
                "unit_number": unit.unit_number,
                "unit_type": unit.unit_type,
                "bedrooms": unit.bedrooms,
                "bathrooms": unit.bathrooms,
                "rent": float(unit.rent),
                "currency": "KES",
            }
            for unit in rows
        ],
        "total": total,
        "offset": offset,
        "limit": limit,
        "next_offset": offset + len(rows) if offset + len(rows) < total else None,
    })


@mobile_api_bp.post(
    "/properties/<int:property_id>/units/<string:unit_public_id>/availability-requests"
)
def create_customer_availability_request(property_id, unit_public_id):
    """Create a customer request and return a private status-tracking token."""
    prop = _customer_visible_properties_query().filter(Property.id == property_id).first()
    if prop is None:
        return _error("Rental property not found.", 404)

    unit = PropertyUnit.query.filter_by(
        public_id=unit_public_id,
        property_id=prop.id,
    ).first()
    if unit is None:
        return _error("Rental unit not found.", 404)
    if _available_customer_units_query(prop.id).filter(PropertyUnit.id == unit.id).first() is None:
        return _error("This unit is no longer available.", 409)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit your contact details as JSON.", 400)
    name = payload.get("full_name")
    phone = payload.get("phone")
    email = payload.get("email")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 150:
        return _error("Enter your full name.", 400)
    if not isinstance(phone, str) or not 7 <= sum(character.isdigit() for character in phone) <= 15:
        return _error("Enter a valid phone number.", 400)
    phone = phone.strip()
    if any(character not in "+0123456789 ()-" for character in phone):
        return _error("Enter a valid phone number.", 400)
    if not isinstance(email, str) or len(email.strip()) > 120:
        return _error("Enter a valid email address.", 400)
    email = email.strip().casefold()
    if (
        not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)
        or len(email) < 5
    ):
        return _error("Enter a valid email address.", 400)

    mobile_requester, workspace_requester = _optional_mobile_identity()
    requester = mobile_requester or workspace_requester
    requester_name = mobile_requester.full_name if mobile_requester else (
        workspace_requester.name if workspace_requester else None
    )
    if requester is not None and (
        not requester.phone_verified
        or requester.email.casefold() != email
        or _normalize_mobile_phone(requester.phone) != _normalize_mobile_phone(phone)
        or requester_name.casefold() != name.strip().casefold()
    ):
        return _error("Use the verified contact details on your account.", 403)

    tracking_token = secrets.token_urlsafe(32)
    availability_request = PropertyAvailabilityRequest(
        public_id=f"rental-request-{secrets.token_hex(12)}",
        access_token_hash=hashlib.sha256(tracking_token.encode("utf-8")).hexdigest(),
        property_id=prop.id,
        unit_id=unit.id,
        requester_user_id=workspace_requester.id if workspace_requester else None,
        requester_mobile_user_id=mobile_requester.id if mobile_requester else None,
        requester_name=name.strip(),
        requester_phone=phone,
        requester_email=email,
        status="requested",
    )
    db.session.add(availability_request)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Unable to save a rental availability request for property %s.", property_id
        )
        return _error("Your request could not be sent. Please try again.", 500)
    return jsonify({
        "request_id": availability_request.public_id,
        "tracking_token": tracking_token,
        "status": availability_request.status,
        "message": "Your availability request was sent to the property.",
    }), 201


@mobile_api_bp.get("/availability-requests/<string:tracking_token>")
def customer_availability_request_status(tracking_token):
    """Read a request decision using the unguessable token returned at submit."""
    if not 32 <= len(tracking_token) <= 128:
        return _error("Availability request not found.", 404)
    token_hash = hashlib.sha256(tracking_token.encode("utf-8")).hexdigest()
    row = PropertyAvailabilityRequest.query.filter_by(
        access_token_hash=token_hash
    ).first()
    if row is None:
        return _error("Availability request not found.", 404)
    return jsonify({
        "request_id": row.public_id,
        "status": row.status,
        "message": row.decision_message or "Your request is waiting for the property.",
        "updated_at": row.updated_at.isoformat(),
        "property": {
            "id": row.property.id,
            "name": row.property.name,
            "organization": row.property.organization.name,
        },
        "unit": {
            "id": row.unit.public_id,
            "unit_number": row.unit.unit_number,
            "unit_type": row.unit.unit_type,
            "rent": float(row.unit.rent),
            "currency": "KES",
        },
        "can_assign": False,
        "connection_status": (
            "active"
            if row.assigned_tenant is not None
            and row.assigned_tenant.connection is not None
            and row.assigned_tenant.connection.status == ConnectionStatus.ACTIVE
            else None
        ),
    })


@mobile_api_bp.post("/availability-requests/<string:tracking_token>/assign")
def assign_customer_availability_request(tracking_token):
    """Mobile customers may request availability but cannot assign themselves."""
    return _error(
        "Assignment must be completed by property staff in People / Customers.",
        409,
    )

@mobile_api_bp.get("/messages")
@mobile_customer_token_required
def get_messages():
    staff_inbox = request.args.get("inbox", "").casefold() == "staff"
    if staff_inbox:
        if "messages.view" not in set(workspace_permission_codes(g.mobile_api_user)):
            return _error("The account lacks permission for this operation.", 403)
        try:
            limit = int(request.args.get("limit", "50"))
            offset = int(request.args.get("offset", "0"))
        except (TypeError, ValueError):
            return _error("Message limit and offset must be numeric.", 400)
        if not 1 <= limit <= 100 or not 0 <= offset <= 100000:
            return _error("Message pagination is outside the permitted range.", 400)
        conversations = (
            MobileUserConversation.query
            .join(
                BusinessConnection,
                BusinessConnection.id == MobileUserConversation.business_connection_id,
            )
            .join(Module, Module.id == BusinessConnection.module_id)
            .filter(
                MobileUserConversation.organization_id == g.mobile_api_user.organization_id,
                BusinessConnection.organization_id == g.mobile_api_user.organization_id,
                BusinessConnection.status == ConnectionStatus.ACTIVE,
                Module.name == "Property Management",
            )
            .order_by(MobileUserConversation.updated_at.desc())
            .offset(offset).limit(limit).all()
        )
        items = []
        for conversation in conversations:
            allowed, context = staff_can_access_customer_conversation(
                g.mobile_api_user, conversation, "messages.view"
            )
            if not allowed:
                continue
            messages = (
                MobileUserMessage.query.filter_by(conversation_id=conversation.id)
                .order_by(MobileUserMessage.created_at.desc(), MobileUserMessage.id.desc())
                .limit(50).all()
            )
            last_message = messages[0] if messages else None
            items.append({
                "id": conversation.id,
                "organization_id": conversation.organization_id,
                "business_connection_id": conversation.business_connection_id,
                "business_name": context["connection"].organization.name,
                "customer_name": context["tenant"].legal_name,
                "property_name": context["property"].name,
                "unit_number": context["lease"].unit.unit_number if context["lease"].unit else None,
                "updated_at": _isoformat(conversation.updated_at),
                "last_message": last_message.body if last_message else "",
                "last_message_at": _isoformat(last_message.created_at) if last_message else None,
                "messages": [
                    {
                        "id": message.id,
                        "sender_mobile_user_id": message.sender_mobile_user_id,
                        "sender_user_id": message.sender_user_id,
                        "sender_is_customer": message.sender_mobile_user_id is not None,
                        "body": message.body,
                        "created_at": _isoformat(message.created_at),
                    }
                    for message in reversed(messages)
                ],
            })
        return jsonify({"items": items, "limit": limit, "offset": offset})

    if getattr(g, "mobile_customer", None) is None:
        denied = _require_permission("messages.view")
        if denied:
            return denied
    user = _mobile_identity()
    identity_filter = _mobile_identity_filter()
    active_connections = {}
    enabled_modules_by_organization = {}
    scoped_connection = getattr(g, "mobile_connection", None)
    owned_connections = (
        [scoped_connection]
        if scoped_connection is not None
        else BusinessConnection.query.filter_by(**identity_filter).all()
    )
    owned_connections, error = _reconcile_mobile_connections(
        owned_connections, hide_ended_property_connections=True
    )
    if error:
        return error
    for connection in owned_connections:
        if connection.status != ConnectionStatus.ACTIVE:
            continue
        if connection.organization_id not in enabled_modules_by_organization:
            enabled_modules_by_organization[connection.organization_id] = {
                module.id
                for module in _enabled_organization_modules(connection.organization_id)
            }
        if (
            _active_organization(connection.organization_id)
            and _workspace_billing_active(connection.organization_id)
            and connection.module_id in enabled_modules_by_organization[connection.organization_id]
        ):
            active_connections[connection.id] = connection.organization_id
    active_connection_ids = set(active_connections)
    conversation_model = MobileUserConversation if isinstance(user, MobileUser) else MobileConversation
    conversation_owner_field = (
        conversation_model.mobile_user_id if isinstance(user, MobileUser)
        else conversation_model.user_id
    )
    conversation_query = conversation_model.query.filter(
            conversation_owner_field == user.id,
            conversation_model.business_connection_id.in_(active_connection_ids or {-1}),
        )
    relationship_id = request.args.get("relationship_id", "").strip()
    if relationship_id:
        try:
            selected_connection_id = int(relationship_id)
        except ValueError:
            return _error("Business connection not found.", 404)
        connection = active_connections.get(selected_connection_id)
        if connection is None:
            return _error("Business connection not found.", 404)
        conversation_query = conversation_query.filter(
            conversation_model.business_connection_id == selected_connection_id
        )
    business_id = request.args.get("business_id", "").strip()
    if business_id:
        organization_id = _business_id_number(business_id)
        if organization_id is None:
            return _error("Business not found.", 404)
        matching_connection_ids = [
            connection_id for connection_id, linked_organization_id in active_connections.items()
            if linked_organization_id == organization_id
        ]
        conversation_query = conversation_query.filter(
            conversation_model.business_connection_id.in_(matching_connection_ids or {-1})
        )
    conversations = (
        conversation_query
        .order_by(conversation_model.updated_at.desc())
        .limit(100)
        .all()
    )
    items = []
    for conversation in conversations:
        if active_connections.get(conversation.business_connection_id) != conversation.organization_id:
            continue
        message_model = MobileUserMessage if isinstance(user, MobileUser) else MobileMessage
        messages = (
            message_model.query.filter_by(conversation_id=conversation.id)
            .order_by(message_model.created_at.asc(), message_model.id.asc())
            .limit(200)
            .all()
        )
        items.append(
            {
                "id": conversation.id,
                "organization_id": conversation.organization_id,
                "customer_user_id": user.id if not isinstance(user, MobileUser) else None,
                "customer_mobile_user_id": user.id if isinstance(user, MobileUser) else None,
                "business_connection_id": conversation.business_connection_id,
                "updated_at": _isoformat(conversation.updated_at),
                "messages": [
                    {
                        "id": message.id,
                        "sender_id": getattr(message, "sender_id", None),
                        "sender_mobile_user_id": getattr(message, "sender_mobile_user_id", None),
                        "sender_user_id": getattr(message, "sender_user_id", None),
                        "sender_is_customer": getattr(message, "sender_mobile_user_id", None) is not None,
                        "body": message.body,
                        "created_at": _isoformat(message.created_at),
                    }
                    for message in messages
                ],
            }
        )
    return jsonify({"items": items})


@mobile_api_bp.post("/messages")
@mobile_customer_token_required
def send_message():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit a message as JSON.", 400)
    body = data.get("body")
    if not isinstance(body, str) or not body.strip() or len(body.strip()) > 4000:
        return _error("Message body must contain 1 to 4000 characters.", 400)
    identity = _mobile_identity()
    if getattr(g, "mobile_customer", None) is None:
        if data.get("conversation_id") is not None:
            if "messages.send" not in set(workspace_permission_codes(identity)):
                return _error("The account lacks permission for this operation.", 403)
        else:
            denied = _require_permission("messages.send")
            if denied:
                return denied

    # Workspace users replying to a mobile customer's tenancy conversation
    # must prove both permission and property scope.
    if getattr(g, "mobile_customer", None) is None and data.get("conversation_id") is not None:
        try:
            conversation_id = int(data.get("conversation_id"))
        except (TypeError, ValueError):
            return _error("A valid conversation_id is required.", 400)
        conversation = MobileUserConversation.query.filter_by(
            id=conversation_id,
            organization_id=identity.organization_id,
        ).first()
        if conversation is None:
            return _error("Conversation not found.", 404)
        allowed, _context = staff_can_access_customer_conversation(
            identity, conversation, "messages.send"
        )
        if not allowed:
            return _error("Conversation not found.", 404)
        try:
            message = MobileUserMessage(
                conversation_id=conversation.id,
                sender_user_id=identity.id,
                body=body.strip(),
            )
            db.session.add(message)
            connection = BusinessConnection.query.filter_by(
                id=conversation.business_connection_id,
                organization_id=conversation.organization_id,
            ).first()
            if connection is not None:
                db.session.add(MobileUserNotification(
                    mobile_user_id=conversation.mobile_user_id,
                    title=f"New message from {connection.organization.name}",
                    body=body.strip()[:500],
                    notification_type="message",
                    details={
                        "business_connection_id": str(connection.id),
                        "business_id": _business_public_id(connection.organization),
                        "business_name": connection.organization.name,
                    },
                ))
            conversation.updated_at = datetime.utcnow()
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Workspace reply to a mobile customer could not be saved.")
            return _error("Unable to send the message.", 500)
        return jsonify({
            "conversation_id": conversation.id,
            "message_id": message.id,
            "sender_is_customer": False,
            "body": message.body,
            "created_at": _isoformat(message.created_at),
        }), 201

    connection = None
    scoped_connection = getattr(g, "mobile_connection", None)
    if scoped_connection is not None:
        try:
            connection_id = int(data.get("relationship_id"))
        except (TypeError, ValueError):
            return _error("A valid business connection is required.", 400)
        if connection_id != scoped_connection.id:
            return _error("Business connection not found.", 404)
        connection = scoped_connection
        organization_id = connection.organization_id
    elif isinstance(identity, MobileUser) and data.get("relationship_id") is not None:
        try:
            connection_id = int(data.get("relationship_id"))
        except (TypeError, ValueError):
            return _error("Business connection not found.", 404)
        connection = BusinessConnection.query.filter_by(
            id=connection_id,
            mobile_user_id=identity.id,
        ).first()
        if connection is None:
            return _error("Business connection not found.", 404)
        if is_property_connection(connection):
            available, changed = reconcile_property_connection(connection)
            if changed:
                try:
                    db.session.commit()
                except SQLAlchemyError:
                    db.session.rollback()
                    current_app.logger.exception(
                        "Unable to synchronize a property message connection with its lease."
                    )
                    return _error("Property connection could not be refreshed. Try again.", 500)
            if not available:
                return _error("An active property tenancy is required to message this business.", 403)
        elif connection.status != ConnectionStatus.ACTIVE:
            return _error("Business connection not found.", 404)
        organization_id = connection.organization_id
    else:
        try:
            organization_id = int(data.get("organization_id"))
        except (TypeError, ValueError):
            return _error("A valid organization_id is required.", 400)
    organization = _active_organization(organization_id)
    if organization is None:
        return _error("The business is unavailable.", 404)
    if connection is None:
        connection = _has_active_connection(identity, organization_id)
    elif not _workspace_billing_active(organization_id):
        connection = None
    if connection is None or Module.query.filter_by(
        id=connection.module_id, status=ModuleStatus.ACTIVE
    ).first() is None:
        return _error("An active business connection is required.", 403)

    mobile_account = isinstance(identity, MobileUser)
    conversation_model = MobileUserConversation if mobile_account else MobileConversation
    conversation_identity = {"mobile_user_id" if mobile_account else "user_id": identity.id}
    conversation = conversation_model.query.filter_by(
        **conversation_identity,
        organization_id=organization_id,
        business_connection_id=connection.id,
    ).first()
    try:
        if conversation is None:
            conversation = conversation_model(
                **conversation_identity,
                organization_id=organization_id,
                business_connection_id=connection.id,
            )
            db.session.add(conversation)
            db.session.flush()
        if mobile_account:
            message = MobileUserMessage(
                conversation_id=conversation.id,
                sender_mobile_user_id=identity.id,
                body=body.strip(),
            )
        else:
            message = MobileMessage(
                conversation_id=conversation.id,
                sender_id=identity.id,
                body=body.strip(),
            )
        db.session.add(message)
        conversation.updated_at = datetime.utcnow()
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Mobile message could not be persisted.")
        return _error("Unable to send the message.", 500)
    return (
        jsonify({
            "conversation_id": conversation.id,
            "message_id": message.id,
            "sender_is_customer": isinstance(identity, MobileUser),
            "body": message.body,
            "created_at": _isoformat(message.created_at),
        }),
        201,
    )


@mobile_api_bp.post("/qr/resolve")
@mobile_token_required
def resolve_qr():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit the QR payload as JSON.", 400)
    validated, error = _validated_qr(data.get("payload"))
    if error:
        return error
    payload, record = validated
    if payload["purpose"] == "join":
        denied = _require_permission("customers.create")
        if denied:
            return denied
        if _has_active_connection(
            g.mobile_api_user, record.organization_id, record.module_id
        ) is None:
            return _error("An active business connection is required.", 403)
    else:
        denied = _require_permission("finance.view", "finance.create")
        if denied:
            return denied
    organization = _active_organization(record.organization_id)
    module = Module.query.filter_by(id=record.module_id).first()
    return jsonify(
        {
            "purpose": record.purpose,
            "organization": {"id": organization.id, "name": organization.name},
            "module": module.name,
            "description": record.description,
            "amount": float(Decimal(record.amount)) if record.amount is not None else None,
            "currency": record.currency,
        }
    )


def _consume_qr_nonce(record):
    result = db.session.execute(
        update(MobileQrNonce)
        .where(
            MobileQrNonce.id == record.id,
            MobileQrNonce.consumed_at.is_(None),
            MobileQrNonce.expires_at > datetime.utcnow(),
        )
        .values(consumed_at=datetime.utcnow())
    )
    return result.rowcount == 1


@mobile_api_bp.post("/qr/join")
@mobile_token_required
def join_business():
    denied = _require_permission("customers.create")
    if denied:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit the QR payload as JSON.", 400)
    validated, error = _validated_qr(data.get("payload"))
    if error:
        return error
    payload, record = validated
    if payload["purpose"] != "join":
        return _error("The QR payload is not a join invitation.", 400)
    connection = _has_active_connection(
        g.mobile_api_user, record.organization_id, record.module_id
    )
    if connection is None:
        return _error("An active business connection is required.", 403)
    try:
        if not _consume_qr_nonce(record):
            db.session.rollback()
            return _error("The QR payload has already been used.", 409)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Mobile QR join could not be recorded.")
        return _error("Unable to complete the join request.", 500)
    return jsonify({"connection_id": connection.id, "status": "Active"}), 200


@mobile_api_bp.post("/payments/dummy")
@mobile_token_required
def dummy_payment():
    if current_app.config.get("UOMS_ENV") == "production":
        return _error("Simulated payments are disabled in production.", 404)
    denied = _require_permission("finance.create")
    if denied:
        return denied
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit payment details as JSON.", 400)
    outcome = data.get("outcome", "success")
    if not isinstance(outcome, str) or outcome not in {"success", "failed"}:
        return _error("Payment outcome must be success or failed.", 400)
    validated, error = _validated_qr(data.get("payload"))
    if error:
        return error
    payload, record = validated
    if payload["purpose"] != "pay" or record.amount is None:
        return _error("The QR payload is not a payment request.", 400)

    prior = MobilePayment.query.filter_by(qr_nonce_id=record.id).first()
    if prior is not None:
        if prior.payer_id != g.mobile_api_user.id:
            return _error("The QR payload has already been used.", 409)
        return jsonify(_payment_json(prior))
    try:
        if not _consume_qr_nonce(record):
            db.session.rollback()
            prior = MobilePayment.query.filter_by(qr_nonce_id=record.id).first()
            if prior is not None and prior.payer_id == g.mobile_api_user.id:
                return jsonify(_payment_json(prior))
            return _error("The QR payload has already been used.", 409)
        payment = MobilePayment(
            payer_id=g.mobile_api_user.id,
            organization_id=record.organization_id,
            qr_nonce_id=record.id,
            amount=Decimal(record.amount),
            currency=record.currency,
            status="succeeded" if outcome == "success" else "failed",
        )
        db.session.add(payment)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Dummy mobile payment could not be persisted.")
        return _error("Unable to record the payment.", 500)
    response = _payment_json(payment)
    response["simulated"] = True
    return jsonify(response), 201


def _payment_json(payment):
    return {
        "payment_id": payment.id,
        "client_request_id": "",
        "status": payment.status,
        "amount": float(payment.amount),
        "currency": payment.currency,
        "simulated": True,
    }
