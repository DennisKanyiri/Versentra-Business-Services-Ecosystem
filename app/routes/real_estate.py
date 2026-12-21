"""
UOMS — Property Management Blueprint
=====================================

HIERARCHY (mirrors the People module's Organization -> Module -> Unit
pattern, specialized for real estate):

    Organization
        -> Property Management (this module)
            -> Property / Estate
                -> Building / Block
                    -> Unit
                        -> Lease (current + historical) -> Tenant
                        -> Maintenance / Expenses / Utilities / Payments

DESIGN PRINCIPLES:

1. Tenant <-> Unit is NEVER a direct, permanent link. The relationship is
   always Tenant -> Lease -> Unit. This is what lets a tenant move between
   units, a unit have lease history, and occupancy be reconstructed at any
   point in time (spec section 55). "Who lives in unit X" is always answered
   by "find the active lease for unit X, then look up its tenant" — see
   get_active_lease_for_unit() / get_current_tenant_for_unit().

2. Every aggregate number (occupancy, expected rent, outstanding balance,
   maintenance-open count, etc.) is computed by the backend, never trusted
   from or expected of the frontend (spec section 42). See the
   aggregate_for_units() service — it's reused at the org/property/building
   level, just fed a different unit subset each time. This is the same
   "isolated calculation service" pattern used in the People module's
   calculate_employee_payment().

3. Every request loads and persists records within the signed-in user's
   organization. Role- and branch-level permission checks can be added at
   this boundary without changing the property data model.
"""

from flask import Blueprint, current_app, g, jsonify, request, render_template, session, url_for
from copy import deepcopy
from calendar import monthrange
from datetime import datetime, date, timedelta
from pathlib import Path
from urllib.parse import urlparse
import hashlib
import math
import secrets
import uuid
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.local import LocalProxy

from .. import db
from ..models.core.employees import Employee
from ..models.core.users import AccountStatus, User
from ..models.core.business_connections import BusinessConnection, ConnectionStatus
from ..models.mobile import MobileCustomerNotification, MobileUserNotification
from ..models.core.modules import Module
from ..models.core.stk_push_configuration import StkPushConfiguration
from ..models.modules.property.buildings import PropertyBuilding
from ..models.modules.property.property_expenses import PropertyExpense
from ..models.modules.property.leases import PropertyLease
from ..models.modules.property.maintenance import PropertyMaintenance
from ..models.modules.property.properties import Property
from ..models.modules.property.units import PropertyUnit, UNIT_TYPES
from ..models.modules.property.expense_allocation import (
    expense_amount_per_lease,
    expense_applies_to_unit as _shared_expense_applies_to_unit,
    expense_lease_count,
    expense_monthly_amount_per_lease,
    period_window,
)
from ..security.workspace_permissions import has_workspace_permission
from ..models.modules.property.persistence import (
    current_property_store,
    load_property_store,
    organization_view,
    persist_property_store,
    store_has_database_changes,
)
from ..models.modules.property.tenants import Tenant as PropertyTenant
from ..models.modules.property.policies import PropertyPolicy, PropertyLeasePolicySnapshot
from ..models.modules.property.availability_requests import PropertyAvailabilityRequest
from ..services.integration_security import CredentialStorageUnavailable, encrypt_secret, encryption_available

real_estate_bp = Blueprint("real_estate", __name__, url_prefix="/real-estate", template_folder="../templates/real_estate", static_folder="../static/real_estate")
_lifecycle_hooks = {}


def register_lifecycle_hook(event_name, callback):
    if not event_name or not callable(callback):
        raise ValueError("A lifecycle event name and callable callback are required.")
    callbacks = _lifecycle_hooks.setdefault(event_name, [])
    if callback not in callbacks:
        callbacks.append(callback)
    return callback


def unregister_lifecycle_hook(event_name, callback):
    callbacks = _lifecycle_hooks.get(event_name, [])
    if callback in callbacks:
        callbacks.remove(callback)
    if not callbacks:
        _lifecycle_hooks.pop(event_name, None)


def emit_lifecycle_event(event_name, payload):
    hook_errors = []
    for callback in tuple(_lifecycle_hooks.get(event_name, [])):
        try:
            callback(payload)
        except Exception as exc:
            current_app.logger.exception("Property lifecycle hook failed for %s.", event_name)
            hook_errors.append(str(exc))
    return hook_errors


def _rent_for_type(unit_type):
    return {
        "Studio": 12000,
        "1 Bedroom": 18000,
        "2 Bedroom": 25000,
        "3 Bedroom": 35000,
        "4 Bedroom": 45000,
        "Office": 25000,
        "Shop": 18000,
        "Warehouse": 40000,
    }.get(unit_type, 0)


# ---------------------------------------------------------------------------
# ORGANIZATION
# ---------------------------------------------------------------------------

ORGANIZATION = LocalProxy(organization_view)

# ---------------------------------------------------------------------------
# ENUMS
# ---------------------------------------------------------------------------

PROPERTY_TYPES = ["Residential Apartments", "Commercial", "Mixed Use", "Gated Community", "Townhouses"]
PROPERTY_STATUSES = ["active", "archived"]

UNIT_STATUSES = ["vacant", "available", "occupied", "reserved", "maintenance", "under_renovation", "inactive"]

PAYMENT_FREQUENCIES = ["Monthly"]
PAYMENT_METHODS = ["M-PESA", "Bank Transfer", "Cash", "Cheque", "Other"]

DEFAULT_PROPERTY_POLICIES = {
    "version": 2,
    "deposit": {
        "mode": "none", "fixed_amount": 0,
        "percentage": 0, "due_timing": "before_occupation", "deadline_days": 0,
        "deductions": [], "refund_within_days": 14,
    },
    "first_month_rent": {
        "due_timing": "within_days", "deadline_days": 7,
        "required_before_occupation": False,
    },
    "mid_month_rent": {
        "mode": "prorated_30_day", "fixed_amount": 0,
        "normal_rent_starts": "next_period",
    },
    "rent_schedule": {
        "frequency": "Monthly", "due_day": 5, "due_weekday": 0, "due_month": 1,
        "grace_period_days": 5,
    },
    "late_payment": {
        "enabled": False, "penalty_mode": "fixed", "penalty_value": 0,
        "maximum_amount": 0,
    },
    "rent_adjustment": {
        "enabled": False, "adjustment_mode": "percentage", "maximum_adjustment": 0,
        "notice_period_days": 90, "minimum_interval_months": 12,
    },
    "payment_rules": {
        "partial_payments": True, "allow_overpayments": True,
        "overpayment_action": "carry",
    },
    "lease_terms": {
        "duration_months": None, "renewal_allowed": True, "termination_notice_days": 30,
    },
    "vacating": {
        "notice_days": 30, "inspection_required": True, "deposit_refund_days": 14,
        "deductions": ["unpaid_rent", "damage_beyond_wear", "unpaid_utilities"],
    },
    "maintenance": {
        "landlord_responsibilities": ["structure", "major_systems", "common_areas"],
        "tenant_responsibilities": ["cleanliness", "minor_damage", "prompt_reporting"],
    },
    "occupancy": {
        "maximum_occupants": None, "subletting_allowed": False,
        "property_use": "as_agreed", "use_restrictions": "",
    },
    "arrears": {
        "default_after_days": 30, "follow_up": "reminder_and_contact",
    },
    "stk_push": {
        "enabled": False,
        "message": "Hello {tenant_name}, pay KES {amount} for {property_name} / {unit_number}.",
    },
    "mobile_app": {"show_manual_payment_instructions": True},
    "manual_methods": [
        {"id": "mpesa_paybill", "enabled": False, "paybill": "", "account_number": "", "instructions": ""},
        {"id": "mpesa_till", "enabled": False, "till_number": "", "instructions": ""},
        {"id": "mpesa_pochi", "enabled": False, "phone_number": "", "instructions": ""},
        {"id": "mpesa_send_money", "enabled": False, "phone_number": "", "recipient_name": "", "instructions": ""},
        {"id": "bank_transfer", "enabled": False, "bank_name": "", "account_name": "", "account_number": "", "branch": "", "instructions": ""},
        {"id": "cash_other", "enabled": False, "method_name": "Cash", "phone_number": "", "instructions": ""},
    ],
}


def _deposit_amount_for_monthly_rent(monthly_rent, deposit_policy):
    mode = (deposit_policy or {}).get("mode", "none")
    if mode == "one_month_rent":
        amount = monthly_rent
    elif mode == "rent_multiple":
        amount = monthly_rent * float(deposit_policy.get("rent_multiple") or 0)
    elif mode == "percentage":
        amount = monthly_rent * float(deposit_policy.get("percentage") or 0) / 100
    elif mode == "fixed_amount":
        amount = float(deposit_policy.get("fixed_amount") or 0)
    else:
        amount = 0
    return round(amount, 2)


def _lease_end_date_for_duration(start_date, duration_months):
    if not duration_months:
        return None
    end_month_index = start_date.month - 1 + int(duration_months)
    end_year = start_date.year + end_month_index // 12
    end_month = end_month_index % 12 + 1
    end_day = min(start_date.day, monthrange(end_year, end_month)[1])
    return date(end_year, end_month, end_day)

LEASE_STATUSES = ["draft", "active", "expiring_soon", "expired", "terminated", "renewed"]

MAINTENANCE_PRIORITIES = ["Low", "Medium", "High", "Urgent"]
MAINTENANCE_STATUSES = ["reported", "acknowledged", "assigned", "in_progress", "awaiting_parts", "completed"]

EXPENSE_CATEGORIES = ["Electricity", "Water", "Security", "Cleaning", "Landscaping", "Plumbing",
                       "Repairs", "Staff", "Contractors", "Insurance", "Internet", "Property Tax",
                       "Garbage", "Equipment", "Management Fee", "Other"]
EXPENSE_FREQUENCIES = ["One-time", "Weekly", "Monthly", "Quarterly", "Annually"]

UTILITY_TYPES = ["Electricity", "Water", "Gas", "Other"]

STAFF_ROLES = ["Owner", "Property Manager", "Accountant", "Caretaker",
               "Maintenance Staff", "Security", "Property Agent"]
TODAY = date.today()  # app "now" for demo purposes (see users.py for the same convention)

# ---------------------------------------------------------------------------
# Organization-scoped persistence is initialized for each request below.

# DATA ACCESS LAYER
# ---------------------------------------------------------------------------

PROPERTIES = LocalProxy(lambda: current_property_store()["properties"])
BUILDINGS = LocalProxy(lambda: current_property_store()["buildings"])
UNITS = LocalProxy(lambda: current_property_store()["units"])
TENANTS = LocalProxy(lambda: current_property_store()["tenants"])
LEASES = LocalProxy(lambda: current_property_store()["leases"])
PAYMENTS = LocalProxy(lambda: current_property_store()["payments"])
MAINTENANCE = LocalProxy(lambda: current_property_store()["maintenance"])
EXPENSES = LocalProxy(lambda: current_property_store()["expenses"])
UTILITIES = LocalProxy(lambda: current_property_store()["utilities"])


@real_estate_bp.before_request
def load_organization_property_data():
    if request.endpoint == "real_estate.static":
        return None
    email = session.get("email")
    if not email:
        return error("Sign in to access Property Management.", 401)
    user = User.query.filter_by(email=email).first()
    if user is None or user.organization_id is None or user.account_status != AccountStatus.ACTIVE:
        return error("A signed-in organization user is required.", 403)
    if not load_property_store(user):
        return error("The user's organization could not be found.", 403)
    g.property_management_user = user
    permission_code = _property_request_permission()
    if permission_code:
        module = Module.query.filter(
            Module.name.ilike("%property%")
        ).first()
        if module is None:
            return error("Property Management is unavailable.", 403)
        property_id = _property_id_for_request()
        if not _can_access_property_request(user, module.id, permission_code, property_id):
            return error("You do not have permission to perform this Property Management action.", 403)
    return None


def _property_request_permission():
    path = request.path.removeprefix("/real-estate")
    method = request.method
    if path in {"/", "/api/meta"}:
        return "property.properties.view"
    if path == "/api/staff":
        return "people.view"
    if path.startswith("/api/nearby-rentals"):
        return "property.properties.view"
    if "/payments" in path:
        return "property.rent.view" if method == "GET" else "property.rent.collect"
    if path.endswith("/terminate") or path.endswith("/renew"):
        return "property.leases.terminate"
    if path.endswith("/lease"):
        return "property.leases.view" if method == "GET" else "property.leases.create"
    if "/tenants" in path or path.endswith("/tenant"):
        return "property.tenants.view"
    if "/leases" in path:
        if method == "GET":
            return "property.leases.view"
        return "property.leases.create"
    if "/maintenance" in path:
        if method == "GET":
            return "property.maintenance.view"
        return "property.maintenance.create" if method == "POST" else "property.maintenance.close"
    if "/expenses" in path:
        return "finance.view" if method == "GET" else "finance.create" if method == "POST" else "finance.edit"
    if "/utilities" in path:
        return "finance.view"
    if "/units" in path or "/buildings" in path:
        if method == "GET":
            return "property.units.view"
        return "property.units.manage"
    if "/policies" in path or "/images" in path or "/payment-options" in path:
        return "property.properties.view" if method == "GET" else "property.properties.edit"
    if path == "/api/properties":
        return "property.properties.view" if method == "GET" else "property.properties.create"
    if path.startswith("/api/properties/"):
        if path.endswith("/restore") or path.endswith("/permanent"):
            return "property.properties.delete"
        return {
            "GET": "property.properties.view",
            "PUT": "property.properties.edit",
            "DELETE": "property.properties.delete",
        }.get(method)
    if path.startswith("/api/units/"):
        return "property.units.view" if method == "GET" else "property.units.manage"
    if path.startswith("/api/"):
        return "property.properties.view"
    return "property.properties.view"


def _property_id_for_request():
    values = request.view_args or {}
    row_id = values.get("property_id")
    if row_id:
        row = g.property_management_rows["properties"].get(str(row_id))
        if row is not None:
            return row.id
        try:
            return int(str(row_id).removeprefix("prop-"))
        except ValueError:
            return None

    for key, model in (
        ("unit_id", PropertyUnit),
        ("building_id", PropertyBuilding),
        ("lease_id", PropertyLease),
        ("maintenance_id", PropertyMaintenance),
        ("expense_id", PropertyExpense),
    ):
        value = values.get(key)
        if value is None:
            continue
        row = None
        try:
            row = db.session.get(model, int(value))
        except (TypeError, ValueError):
            pass
        if row is None:
            row = model.query.filter_by(public_id=str(value)).first()
        if row is not None:
            if key == "unit_id":
                return row.property_id
            if key == "building_id":
                return row.property_id
            if key == "lease_id":
                return row.property_id
            return row.property_id
    payload = request.get_json(silent=True) or {}
    property_id = payload.get("property_id")
    if property_id:
        row = g.property_management_rows["properties"].get(str(property_id))
        if row is not None:
            return row.id
    return None


def _can_access_property_request(user, module_id, permission_code, property_id):
    if has_workspace_permission(user, permission_code):
        return True
    if property_id is not None:
        if not Property.query.filter_by(
            id=property_id, organization_id=user.organization_id
        ).first():
            return False
        return has_workspace_permission(
            user, permission_code, module_id=module_id,
            resource_type="property", resource_id=property_id,
        )
    if has_workspace_permission(user, permission_code, module_id=module_id):
        return True
    return bool(_visible_property_ids(user, module_id, permission_code))


def _visible_property_ids(user, module_id, permission_code):
    property_ids = Property.query.filter_by(
        organization_id=user.organization_id
    ).with_entities(Property.id).all()
    return {
        row.id for row in property_ids
        if has_workspace_permission(
            user, permission_code, module_id=module_id,
            resource_type="property", resource_id=row.id,
        )
    }


def _property_id_from_key(value):
    row = g.property_management_rows["properties"].get(str(value))
    if row is not None:
        return row.id
    try:
        return int(str(value).removeprefix("prop-"))
    except ValueError:
        return None


def _visible_property_ids_for_current_request(permission_code):
    user = g.property_management_user
    module = Module.query.filter(Module.name.ilike("%property%")).first()
    if module is None:
        return set()
    if has_workspace_permission(user, permission_code, module_id=module.id):
        return {
            row.id for row in Property.query.filter_by(
                organization_id=user.organization_id
            ).with_entities(Property.id).all()
        }
    return _visible_property_ids(user, module.id, permission_code)


def _property_ui_permissions(property_id):
    """Expose scoped capability flags so the property UI can hide unavailable actions."""
    module = Module.query.filter(Module.name.ilike("%property%")).first()
    if module is None:
        return {}
    permission_codes = (
        "property.properties.edit",
        "property.units.manage",
        "property.leases.create",
        "property.leases.terminate",
        "property.rent.collect",
        "property.maintenance.create",
        "property.maintenance.close",
        "finance.create",
        "finance.edit",
    )
    return {
        code: has_workspace_permission(
            g.property_management_user,
            code,
            module_id=module.id,
            resource_type="property",
            resource_id=property_id,
        )
        for code in permission_codes
    }


@real_estate_bp.after_request
def save_organization_property_data(response):
    if request.endpoint == "real_estate.static" or not hasattr(g, "property_management_store"):
        return response
    if response.status_code >= 400:
        db.session.rollback()
        return response
    if not store_has_database_changes():
        return response
    try:
        persist_property_store()
        db.session.commit()
    except (SQLAlchemyError, ValueError):
        db.session.rollback()
        current_app.logger.exception("Unable to persist Property Management changes.")
        return error("Property Management changes could not be saved. Please try again.", 500)
    return response


def get_property(property_id):
    return next((p for p in PROPERTIES if p["id"] == property_id), None)


def _property_policy_row(property_id):
    property_row = g.property_management_rows["properties"].get(property_id)
    if property_row is None:
        return None, None
    policy = PropertyPolicy.query.filter_by(property_id=property_row.id).first()
    return property_row, policy


def _stk_credentials_json(configuration):
    if configuration is None:
        return {
            "configured": False,
            "enabled": False,
            "environment": "sandbox",
            "transaction_type": "paybill",
            "shortcode": "",
        }
    configured = bool(
        configuration.shortcode
        and configuration.consumer_key_encrypted
        and configuration.consumer_secret_encrypted
        and configuration.passkey_encrypted
    )
    return {
        "configured": configured,
        "enabled": bool(configuration.enabled and configured),
        "environment": configuration.environment,
        "transaction_type": configuration.transaction_type,
        "shortcode": configuration.shortcode,
    }


def _save_stk_credentials(property_id, payload, enabled):
    raw = payload.get("stk_credentials")
    if raw is None:
        row = StkPushConfiguration.query.filter_by(property_id=property_id).first()
        if enabled and (row is None or not _stk_credentials_json(row)["configured"]):
            raise ValueError("Enter this property's Daraja credentials before enabling STK Push.")
        if row is not None:
            row.enabled = bool(enabled)
        return row
    if not isinstance(raw, dict):
        raise ValueError("Enter the property's Daraja configuration as an object.")
    row = StkPushConfiguration.query.filter_by(property_id=property_id).first()
    fields = ("consumer_key", "consumer_secret", "passkey", "shortcode")
    has_input = any(str(raw.get(key) or "").strip() for key in fields)
    if row is None and not has_input and not enabled:
        return None

    environment = str(raw.get("environment") or (row.environment if row else "sandbox")).strip().casefold()
    transaction_type = str(raw.get("transaction_type") or (row.transaction_type if row else "paybill")).strip().casefold()
    shortcode = str(raw.get("shortcode") or (row.shortcode if row else "")).strip()
    if environment not in {"sandbox", "production"}:
        raise ValueError("Choose the Daraja sandbox or production environment.")
    if transaction_type not in {"paybill", "till"}:
        raise ValueError("Choose PayBill or Till for this property.")
    if shortcode and (not shortcode.isdigit() or not 5 <= len(shortcode) <= 10):
        raise ValueError("Enter a valid Daraja shortcode.")

    secret_values = {}
    for key in ("consumer_key", "consumer_secret", "passkey"):
        value = str(raw.get(key) or "").strip()
        if value and len(value) > 512:
            raise ValueError("Daraja credentials must be no more than 512 characters.")
        secret_values[key] = value
    existing_has_credentials = bool(
        row
        and row.consumer_key_encrypted
        and row.consumer_secret_encrypted
        and row.passkey_encrypted
    )
    complete = bool(shortcode and all(secret_values.values())) or bool(
        shortcode and existing_has_credentials and all(not value for value in secret_values.values())
    )
    if enabled and not complete:
        raise ValueError("Enter the shortcode, consumer key, consumer secret and passkey to enable STK Push.")
    if enabled and (
        not current_app.config.get("PUBLIC_BASE_URL")
        or len(current_app.config.get("DARAJA_CALLBACK_TOKEN", "")) < 32
        or not encryption_available()
    ):
        raise CredentialStorageUnavailable(
            "Configure the integration encryption key, public callback URL and a 32-character Daraja callback token before enabling STK Push."
        )
    if has_input and not complete:
        raise ValueError("Complete all Daraja credential fields before saving.")

    if row is None:
        row = StkPushConfiguration(property_id=property_id)
        db.session.add(row)
    row.environment = environment
    row.transaction_type = transaction_type
    row.shortcode = shortcode
    for key, column in (
        ("consumer_key", "consumer_key_encrypted"),
        ("consumer_secret", "consumer_secret_encrypted"),
        ("passkey", "passkey_encrypted"),
    ):
        if secret_values[key]:
            setattr(row, column, encrypt_secret(secret_values[key]))
    row.enabled = bool(enabled)
    return row


def _policy_config_for_write(payload):
    config = deepcopy(DEFAULT_PROPERTY_POLICIES)
    deposit = payload.get("deposit") if isinstance(payload.get("deposit"), dict) else {}
    first_month = payload.get("first_month_rent") if isinstance(payload.get("first_month_rent"), dict) else {}
    mid_month = payload.get("mid_month_rent") if isinstance(payload.get("mid_month_rent"), dict) else {}
    stk_push = payload.get("stk_push") if isinstance(payload.get("stk_push"), dict) else {}
    mobile_app = payload.get("mobile_app") if isinstance(payload.get("mobile_app"), dict) else {}

    def number(source, key, default, label, maximum=1000000000):
        try:
            value = float(source.get(key, default) or 0)
        except (TypeError, ValueError):
            raise ValueError(f"{label} must be a valid number.")
        if not math.isfinite(value) or value < 0 or value > maximum:
            raise ValueError(f"{label} is outside the allowed range.")
        return value

    def integer(source, key, default, label, minimum=0, maximum=3650, nullable=False):
        raw = source.get(key, default)
        if nullable and raw in (None, ""):
            return None
        try:
            value = int(raw)
        except (TypeError, ValueError):
            raise ValueError(f"{label} must be a whole number.")
        if value < minimum or value > maximum:
            raise ValueError(f"{label} must be between {minimum} and {maximum}.")
        return value

    def choices(source, key, default, allowed, label):
        value = source.get(key, default)
        if value not in allowed:
            raise ValueError(f"Choose a valid {label}.")
        return value

    def string_list(source, key, allowed, label):
        values = source.get(key, [])
        if not isinstance(values, list) or any(value not in allowed for value in values):
            raise ValueError(f"Choose valid {label} options.")
        return list(dict.fromkeys(values))

    # rent_multiple remains accepted only so older saved policies can be
    # explicitly replaced without changing existing lease snapshots.
    deposit_modes = {"none", "one_month_rent", "rent_multiple", "percentage", "fixed_amount"}
    mid_month_modes = {"prorated_30_day", "full_month", "fixed_amount", "no_rent"}
    deposit_mode = deposit.get("mode", config["deposit"]["mode"])
    first_rent_mode = mid_month.get("mode", config["mid_month_rent"]["mode"])
    if first_rent_mode == "prorated_calendar_days":
        first_rent_mode = "prorated_30_day"
    config["deposit"]["mode"] = deposit_mode
    config["mid_month_rent"]["mode"] = first_rent_mode
    if deposit_mode not in deposit_modes:
        raise ValueError("Choose a valid deposit rule.")
    if first_rent_mode not in mid_month_modes:
        raise ValueError("Choose a valid first-month rent rule.")

    if deposit_mode == "none":
        # Ignore stale disabled values; they have no payment, deadline or
        # refund meaning until the owner selects a deposit rule again.
        config["deposit"].update({
            "fixed_amount": 0, "percentage": 0,
            "due_timing": "before_occupation", "deadline_days": 0,
            "deductions": [], "refund_within_days": 14,
        })
    else:
        config["deposit"].update({
            "fixed_amount": number(deposit, "fixed_amount", 0, "Fixed deposit") if deposit_mode == "fixed_amount" else 0,
            "percentage": number(deposit, "percentage", 0, "Deposit percentage", 100) if deposit_mode == "percentage" else 0,
            "due_timing": choices(deposit, "due_timing", config["deposit"]["due_timing"], {"before_occupation", "within_days"}, "deposit payment deadline"),
            "deadline_days": integer(deposit, "deadline_days", config["deposit"]["deadline_days"], "Deposit deadline"),
            "deductions": string_list(deposit, "deductions", {"unpaid_rent", "damage_beyond_wear", "unpaid_utilities", "cleaning"}, "deposit deduction"),
            "refund_within_days": integer(deposit, "refund_within_days", 14, "Deposit refund period", 0),
        })
        if deposit_mode == "rent_multiple":
            config["deposit"]["rent_multiple"] = number(deposit, "rent_multiple", 1, "Deposit rent multiple", 100)
        if config["deposit"]["due_timing"] == "within_days" and config["deposit"]["deadline_days"] < 1:
            raise ValueError("Set a deposit deadline of at least one day, or choose payment before occupation.")
        if deposit_mode == "fixed_amount" and config["deposit"]["fixed_amount"] <= 0:
            raise ValueError("A fixed deposit must be greater than zero.")
        if deposit_mode == "rent_multiple" and config["deposit"]["rent_multiple"] <= 0:
            raise ValueError("A rent-multiple deposit must be greater than zero.")
        if deposit_mode == "percentage" and config["deposit"]["percentage"] <= 0:
            raise ValueError("A percentage deposit must be greater than zero.")
    required_before_occupation = bool(first_month.get("required_before_occupation", False))
    config["first_month_rent"].update({
        "due_timing": choices(first_month, "due_timing", config["first_month_rent"]["due_timing"], {"before_occupation", "within_days"}, "first rent payment deadline"),
        "deadline_days": integer(first_month, "deadline_days", config["first_month_rent"]["deadline_days"], "First rent deadline"),
        "required_before_occupation": required_before_occupation,
    })
    if required_before_occupation:
        # Requiring the full move-in amount before occupation takes precedence
        # over separate post-start payment windows for rent or deposit.
        config["first_month_rent"].update({"due_timing": "before_occupation", "deadline_days": 0})
        config["deposit"].update({"due_timing": "before_occupation", "deadline_days": 0})
    if config["first_month_rent"]["due_timing"] == "within_days" and config["first_month_rent"]["deadline_days"] < 1:
        raise ValueError("Set a first rent deadline of at least one day, or choose payment before occupation.")
    config["mid_month_rent"].update({
        "fixed_amount": number(mid_month, "fixed_amount", 0, "Fixed first-month rent"),
        "normal_rent_starts": choices(mid_month, "normal_rent_starts", "next_period", {"next_period", "lease_start"}, "normal rent start"),
    })
    if config["mid_month_rent"]["mode"] == "fixed_amount" and config["mid_month_rent"]["fixed_amount"] <= 0:
        raise ValueError("A fixed first-month rent amount must be greater than zero.")

    schedule = payload.get("rent_schedule") if isinstance(payload.get("rent_schedule"), dict) else {}
    frequency = choices(schedule, "frequency", "Monthly", {"Monthly"}, "rent frequency")
    due_day = integer(schedule, "due_day", 5, "Rent due day", 1, 31) if frequency in {"Monthly", "Quarterly", "Annually"} else 5
    due_weekday = integer(schedule, "due_weekday", 0, "Weekly due day", 0, 6) if frequency == "Weekly" else 0
    due_month = integer(schedule, "due_month", 1, "Annual due month", 1, 12) if frequency == "Annually" else 1
    config["rent_schedule"].update({
        "frequency": frequency,
        "due_day": due_day,
        "due_weekday": due_weekday,
        "due_month": due_month,
        "grace_period_days": integer(schedule, "grace_period_days", 5, "Grace period"),
    })
    late = payload.get("late_payment") if isinstance(payload.get("late_payment"), dict) else {}
    config["late_payment"].update({
        "enabled": bool(late.get("enabled", False)),
        "penalty_mode": choices(late, "penalty_mode", "fixed", {"fixed", "percentage"}, "late payment penalty method"),
        "penalty_value": number(late, "penalty_value", 0, "Late payment penalty", 1000000000),
        "maximum_amount": number(late, "maximum_amount", 0, "Maximum late payment penalty", 1000000000),
    })
    if config["late_payment"]["enabled"] and config["late_payment"]["penalty_value"] <= 0:
        raise ValueError("Set a positive penalty amount or percentage, or turn late penalties off.")
    if config["late_payment"]["penalty_mode"] == "percentage" and config["late_payment"]["penalty_value"] > 100:
        raise ValueError("A late-payment penalty percentage cannot exceed 100%.")

    adjustment = payload.get("rent_adjustment") if isinstance(payload.get("rent_adjustment"), dict) else {}
    config["rent_adjustment"].update({
        "enabled": bool(adjustment.get("enabled", False)),
        "adjustment_mode": choices(adjustment, "adjustment_mode", "percentage", {"percentage", "fixed"}, "rent adjustment method"),
        "maximum_adjustment": number(adjustment, "maximum_adjustment", 0, "Maximum rent adjustment", 1000000000),
        "notice_period_days": integer(adjustment, "notice_period_days", 90, "Rent adjustment notice period"),
        "minimum_interval_months": integer(adjustment, "minimum_interval_months", 12, "Minimum rent adjustment interval", 1, 600),
    })
    if config["rent_adjustment"]["adjustment_mode"] == "percentage" and config["rent_adjustment"]["maximum_adjustment"] > 100:
        raise ValueError("A rent adjustment percentage cannot exceed 100%.")
    rules = payload.get("payment_rules") if isinstance(payload.get("payment_rules"), dict) else {}
    config["payment_rules"].update({
        "partial_payments": bool(rules.get("partial_payments", True)),
        "allow_overpayments": bool(rules.get("allow_overpayments", True)),
        "overpayment_action": choices(rules, "overpayment_action", "carry", {"carry", "refund"}, "overpayment treatment"),
    })
    terms = payload.get("lease_terms") if isinstance(payload.get("lease_terms"), dict) else {}
    config["lease_terms"].update({
        "duration_months": integer(terms, "duration_months", None, "Lease duration", 1, 600, nullable=True),
        "renewal_allowed": bool(terms.get("renewal_allowed", True)),
        "termination_notice_days": integer(terms, "termination_notice_days", 30, "Lease termination notice period"),
    })
    vacating = payload.get("vacating") if isinstance(payload.get("vacating"), dict) else {}
    config["vacating"].update({
        "notice_days": integer(vacating, "notice_days", 30, "Vacating notice period"),
        "inspection_required": bool(vacating.get("inspection_required", True)),
        "deposit_refund_days": config["deposit"]["refund_within_days"],
        "deductions": string_list(vacating, "deductions", {"unpaid_rent", "damage_beyond_wear", "unpaid_utilities", "cleaning"}, "vacating deduction"),
    })
    maintenance = payload.get("maintenance") if isinstance(payload.get("maintenance"), dict) else {}
    maintenance_options = {"structure", "major_systems", "common_areas", "cleanliness", "minor_damage", "prompt_reporting"}
    config["maintenance"].update({
        "landlord_responsibilities": string_list(maintenance, "landlord_responsibilities", maintenance_options, "landlord maintenance responsibility"),
        "tenant_responsibilities": string_list(maintenance, "tenant_responsibilities", maintenance_options, "tenant maintenance responsibility"),
    })
    if set(config["maintenance"]["landlord_responsibilities"]) & set(config["maintenance"]["tenant_responsibilities"]):
        raise ValueError("Assign each maintenance responsibility to management or the tenant, not both.")
    occupancy = payload.get("occupancy") if isinstance(payload.get("occupancy"), dict) else {}
    maximum_occupants = integer(occupancy, "maximum_occupants", None, "Maximum occupants", 1, 100, nullable=True)
    restrictions = str(occupancy.get("use_restrictions", "") or "").strip()
    if len(restrictions) > 1000:
        raise ValueError("Use restrictions must be 1,000 characters or fewer.")
    config["occupancy"].update({
        "maximum_occupants": maximum_occupants,
        "subletting_allowed": bool(occupancy.get("subletting_allowed", False)),
        "property_use": choices(occupancy, "property_use", "as_agreed", {"as_agreed", "residential", "commercial"}, "permitted use"),
        "use_restrictions": restrictions,
    })
    arrears = payload.get("arrears") if isinstance(payload.get("arrears"), dict) else {}
    config["arrears"].update({
        "default_after_days": integer(arrears, "default_after_days", 30, "Rent arrears default period"),
        "follow_up": choices(arrears, "follow_up", "reminder_and_contact", {"reminder", "reminder_and_contact", "formal_notice"}, "arrears follow-up procedure"),
    })

    config["stk_push"]["enabled"] = bool(stk_push.get("enabled", False))
    message = str(stk_push.get("message", config["stk_push"]["message"])).strip()
    if len(message) > 500:
        raise ValueError("The STK Push message must be 500 characters or fewer.")
    if config["stk_push"]["enabled"] and not message:
        raise ValueError("Add the customer message before enabling M-PESA STK Push.")
    config["stk_push"]["message"] = message
    config["mobile_app"]["show_manual_payment_instructions"] = bool(
        mobile_app.get("show_manual_payment_instructions", True)
    )

    methods = payload.get("manual_methods")
    methods_by_id = {
        item.get("id"): item for item in methods if isinstance(item, dict)
    } if isinstance(methods, list) else {}
    for method in config["manual_methods"]:
        submitted = methods_by_id.get(method["id"], {})
        method["enabled"] = bool(submitted.get("enabled", False))
        for key in method:
            if key in ("id", "enabled"):
                continue
            value = str(submitted.get(key, method[key]) or "").strip()
            if len(value) > 500:
                raise ValueError("Payment details must be 500 characters or fewer.")
            method[key] = value

    if config["mobile_app"]["show_manual_payment_instructions"]:
        enabled = [method for method in config["manual_methods"] if method["enabled"]]
        if not enabled:
            raise ValueError("Enable at least one manual payment method, or turn off mobile payment instructions.")
        for method in enabled:
            required_fields = {
                "mpesa_paybill": ("paybill", "account_number"),
                "mpesa_till": ("till_number",),
                "mpesa_pochi": ("phone_number",),
                "mpesa_send_money": ("phone_number", "recipient_name"),
                "bank_transfer": ("bank_name", "account_name", "account_number"),
                "cash_other": ("method_name", "instructions"),
            }.get(method["id"], ())
            if any(not method.get(field) for field in required_fields):
                raise ValueError("Complete the required details for every enabled manual payment method.")

    config["extension"] = payload.get("extension") if isinstance(payload.get("extension"), dict) else {}
    return config


def get_building(building_id):
    return next((b for b in BUILDINGS if b["id"] == building_id), None)


def get_unit(unit_id):
    return next((u for u in UNITS if u["id"] == unit_id), None)


def get_tenant(tenant_id):
    return next((t for t in TENANTS if t["id"] == tenant_id), None)


def persist_tenant_account(tenant):
    manager_email = session.get("email")
    if not manager_email:
        return

    manager = User.query.filter_by(email=manager_email).first()
    if not manager or not manager.organization_id:
        return

    record = PropertyTenant.query.filter_by(
        organization_id=manager.organization_id,
        tenant_number=tenant["tenant_number"],
    ).first()
    if record:
        tenant["system_tenant_id"] = record.id


def update_persisted_tenant_status(tenant, status):
    if not tenant:
        return
    tenant["status"] = status.lower()
    if status.lower() == "archived":
        tenant["archived_at"] = datetime.utcnow().isoformat()


def buildings_for_property(property_id):
    return [b for b in BUILDINGS if b["property_id"] == property_id]


def units_for_building(building_id):
    return [u for u in UNITS if u["building_id"] == building_id]


def units_for_property(property_id):
    return [u for u in UNITS if u["property_id"] == property_id]


def building_belongs_to_property(building_id, property_id):
    b = get_building(building_id)
    return b is not None and b["property_id"] == property_id


def unit_belongs_to_building(unit_id, building_id):
    u = get_unit(unit_id)
    return u is not None and u["building_id"] == building_id


def get_active_lease_for_unit(unit_id):
    """A unit's occupancy is ALWAYS derived through its lease, never a
    direct tenant pointer (spec section 55/14)."""
    active = [l for l in LEASES if l["unit_id"] == unit_id and l["status"] in ("active", "expiring_soon")]
    return active[0] if active else None


def get_current_tenant_for_unit(unit_id):
    lease = get_active_lease_for_unit(unit_id)
    return get_tenant(lease["tenant_id"]) if lease else None


def leases_for_unit_history(unit_id):
    return sorted([l for l in LEASES if l["unit_id"] == unit_id], key=lambda l: l["start_date"], reverse=True)


def payments_for_lease(lease_id):
    return [p for p in PAYMENTS if p["lease_id"] == lease_id]


def success(data=None, message=""):
    return jsonify({"status": "success", "data": data if data is not None else [], "message": message})


def error(message, code=400):
    resp = jsonify({"status": "error", "message": message})
    resp.status_code = code
    return resp


# ---------------------------------------------------------------------------
# AGGREGATION SERVICE — reused at org / property / building level
# (spec sections 2, 42, 43 — always computed backend-side, never trusted
# from the frontend)
# ---------------------------------------------------------------------------

def upload_owner_key():
    identity = str(session.get("email") or session.get("user_id") or ORGANIZATION["id"])
    return hashlib.sha256(identity.strip().lower().encode("utf-8")).hexdigest()[:24]


def save_image_uploads(files, entity_type, entity_id):
    files = [file for file in files if file and file.filename]
    if not files:
        return []
    if len(files) > 12:
        raise ValueError("Upload no more than 12 images at a time.")

    owner_key = upload_owner_key()
    signatures = {
        ".jpg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
        ".png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
        ".webp": lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    }
    prepared = []

    for image in files:
        extension = Path(image.filename).suffix.lower()
        signature_check = signatures.get(extension)
        if not signature_check:
            raise ValueError("Images must be JPG, PNG, or WebP files.")

        image_bytes = image.stream.read(8 * 1024 * 1024 + 1)
        if len(image_bytes) > 8 * 1024 * 1024:
            raise ValueError("Each image must be 8 MB or smaller.")
        if not signature_check(image_bytes):
            raise ValueError("An uploaded file is not a valid image.")
        prepared.append((extension, image_bytes))

    upload_dir = Path(current_app.root_path) / "static" / "real_estate" / "uploads" / owner_key / entity_type / entity_id
    upload_dir.mkdir(parents=True, exist_ok=True)
    saved = []
    for extension, image_bytes in prepared:
        image_id = uuid.uuid4().hex
        filename = f"{image_id}{extension}"
        (upload_dir / filename).write_bytes(image_bytes)
        saved.append({
            "id": image_id,
            "url": url_for(
                "real_estate.static",
                filename=f"uploads/{owner_key}/{entity_type}/{entity_id}/{filename}",
            ),
        })

    return saved


def recurring_monthly_amount(expense):
    amount = float(expense["amount"])
    if not expense.get("recurring"):
        return amount
    frequency = expense.get("frequency", "Monthly")
    return {
        "Weekly": amount * 52 / 12,
        "Monthly": amount,
        "Quarterly": amount / 3,
        "Annually": amount / 12,
    }.get(frequency, amount)


def expense_applies_to_unit(expense, unit):
    return _shared_expense_applies_to_unit(expense, unit)


def _expense_active_lease_count(expense, period_start, period_end):
    cache = getattr(g, "property_expense_lease_count_cache", None)
    if cache is None:
        cache = {}
        g.property_expense_lease_count_cache = cache
    cache_key = (expense.get("id"), period_start, period_end)
    if cache_key not in cache:
        units_by_id = getattr(g, "property_expense_units_by_id", None)
        if units_by_id is None:
            units_by_id = {item["id"]: item for item in UNITS}
            g.property_expense_units_by_id = units_by_id
        cache[cache_key] = expense_lease_count(
            expense,
            LEASES,
            lambda lease: units_by_id.get(lease.get("unit_id")),
            period_start,
            period_end,
        )
    return cache[cache_key]


def unit_expense_total(unit, period=None, payment_frequency="Monthly"):
    total = 0.0
    period_start, period_end = period_window(period, payment_frequency, TODAY)
    for expense in EXPENSES:
        if not expense_applies_to_unit(expense, unit):
            continue
        lease_count = _expense_active_lease_count(expense, period_start, period_end)
        lease_count = max(lease_count, 1)
        if not expense.get("recurring"):
            if period and billing_period_for_date(expense.get("date") or TODAY.isoformat(), payment_frequency) == period:
                total += expense_amount_per_lease(expense, lease_count)
            continue
        monthly = expense_monthly_amount_per_lease(expense, lease_count)
        total += monthly * {
            "Daily": 12 / 365, "Weekly": 12 / 52, "Monthly": 1,
            "Quarterly": 3, "Annually": 12,
        }.get(payment_frequency, 1)
    return total


def _period_multiplier(frequency):
    return {
        "Daily": 12 / 365, "Weekly": 12 / 52, "Monthly": 1,
        "Quarterly": 3, "Annually": 12,
    }.get(frequency, 1)


def billing_period_for_date(value, frequency):
    value = date.fromisoformat(value) if isinstance(value, str) else value
    if frequency == "Daily":
        return value.isoformat()
    if frequency == "Weekly":
        week = value.isocalendar()
        return f"{week.year}-W{week.week:02d}"
    if frequency == "Quarterly":
        quarter = (value.month - 1) // 3 + 1
        return f"Q{quarter} {value.year}"
    if frequency == "Annually":
        return str(value.year)
    return value.strftime("%B %Y")


def _period_due_date(lease, period):
    frequency = lease.get("payment_frequency", "Monthly")
    config = _policy_config_for_lease(lease)
    try:
        start_date = date.fromisoformat(str(lease.get("start_date"))[:10])
    except (TypeError, ValueError):
        start_date = None
    if start_date and billing_period_for_date(start_date, frequency) == period:
        if config.get("mid_month_rent", {}).get("normal_rent_starts", "next_period") == "next_period":
            first_rent = config.get("first_month_rent", {})
            if first_rent.get("due_timing") == "within_days":
                return start_date + timedelta(days=int(first_rent.get("deadline_days", 0)))
            return start_date
    if frequency == "Daily":
        return date.fromisoformat(period)
    if frequency == "Weekly":
        year_text, week_text = period.split("-W", 1)
        week_start = date.fromisocalendar(int(year_text), int(week_text), 1)
        weekday = int(config.get("rent_schedule", {}).get("due_weekday", 0))
        return week_start + timedelta(days=weekday)
    if frequency == "Quarterly":
        quarter_text, year_text = period.split(" ", 1)
        month = (int(quarter_text[1:]) - 1) * 3 + 1
        year = int(year_text)
    elif frequency == "Annually":
        year = int(period)
        month = int(config.get("rent_schedule", {}).get("due_month", 1))
    else:
        month_name, year_text = period.rsplit(" ", 1)
        year = int(year_text)
        month = datetime.strptime(month_name, "%B").month
    schedule = config.get("rent_schedule", {})
    due_day = int(schedule.get("due_day", lease.get("payment_due_day", 5)) or 1)
    return date(year, month, min(due_day, monthrange(year, month)[1]))


def _property_lease_snapshot(lease):
    cache = getattr(g, "property_policy_snapshot_cache", None)
    if cache is None:
        cache = {}
        g.property_policy_snapshot_cache = cache
    lease_id = lease.get("id")
    if lease_id in cache:
        return cache[lease_id]
    row = g.property_management_rows.get("leases", {}).get(lease.get("id")) if hasattr(g, "property_management_rows") else None
    snapshot = PropertyLeasePolicySnapshot.query.filter_by(lease_id=row.id).first() if row else None
    cache[lease_id] = snapshot
    return snapshot


def _policy_config_for_lease(lease):
    snapshot = _property_lease_snapshot(lease)
    if snapshot and isinstance(snapshot.configuration_snapshot, dict) and snapshot.configuration_snapshot:
        return snapshot.configuration_snapshot
    if isinstance(lease.get("policy_snapshot"), dict) and lease["policy_snapshot"]:
        return lease["policy_snapshot"]
    property_row = g.property_management_rows.get("properties", {}).get(lease.get("property_id")) if hasattr(g, "property_management_rows") else None
    policy = PropertyPolicy.query.filter_by(property_id=property_row.id).first() if property_row else None
    return policy.configuration if policy and isinstance(policy.configuration, dict) else deepcopy(DEFAULT_PROPERTY_POLICIES)


def _late_payment_penalty(lease, period, as_of):
    configuration = _policy_config_for_lease(lease)
    policy = configuration.get("late_payment", {})
    if not policy.get("enabled"):
        return 0.0
    existing = [
        payment for payment in PAYMENTS
        if payment.get("lease_id") == lease["id"] and payment.get("period") == period
        and (payment.get("late_fee_amount", 0) or payment.get("late_fee_waived"))
    ]
    if existing:
        if any(payment.get("late_fee_waived") for payment in existing):
            return 0.0
        return round(sum(float(payment.get("late_fee_amount", 0) or 0) for payment in existing), 2)
    due_date = _period_due_date(lease, period)
    grace_days = int(configuration.get("rent_schedule", {}).get("grace_period_days", lease.get("grace_period_days", 5)))
    if as_of <= due_date + timedelta(days=grace_days):
        return 0.0
    value = float(policy.get("penalty_value", 0) or 0)
    period_rent = _lease_period_rent_amount(lease, period)
    penalty = value if policy.get("penalty_mode") == "fixed" else period_rent * value / 100
    maximum = float(policy.get("maximum_amount", 0) or 0)
    if maximum > 0:
        penalty = min(penalty, maximum)
    return round(max(penalty, 0), 2)


def _late_fee_already_assessed(lease_id, period):
    """A late fee is assessed once per rent period, even if rent is paid in parts."""
    return any(
        payment.get("lease_id") == lease_id
        and payment.get("period") == period
        and (float(payment.get("late_fee_amount", 0) or 0) > 0 or payment.get("late_fee_waived"))
        for payment in PAYMENTS
    )


def lease_period_due(lease, period):
    return float(lease_period_base_due(lease, period))


def _lease_period_rent_amount(lease, period):
    period_rent = float(lease.get("rent", 0) or 0)
    configuration = _policy_config_for_lease(lease)
    try:
        start_date = date.fromisoformat(str(lease.get("start_date"))[:10])
    except (TypeError, ValueError):
        return period_rent
    snapshot = _property_lease_snapshot(lease)
    if (
        billing_period_for_date(start_date, lease.get("payment_frequency", "Monthly")) == period
        and configuration.get("mid_month_rent", {}).get("normal_rent_starts", "next_period") == "next_period"
        and snapshot is not None
        and not configuration.get("legacy_terms_snapshot")
    ):
        return float(snapshot.first_month_rent_due or 0)
    return period_rent


def lease_period_charge_breakdown(lease, period):
    unit = get_unit(lease["unit_id"])
    if not unit:
        return {
            "rent_due": round(float(lease["rent"] or 0), 2),
            "service_charge_due": round(float(lease.get("service_charge") or 0), 2),
            "allocated_expenses_due": 0.0,
        }
    period_rent = _lease_period_rent_amount(lease, period)
    return {
        "rent_due": round(period_rent, 2),
        "service_charge_due": round(float(lease.get("service_charge") or 0), 2),
        "allocated_expenses_due": round(
            unit_expense_total(unit, period=period, payment_frequency=lease.get("payment_frequency", "Monthly")),
            2,
        ),
    }


def lease_period_base_due(lease, period):
    return sum(lease_period_charge_breakdown(lease, period).values())


def lease_credit_balance(lease_id):
    return sum(
        float(payment.get("credit_issued", 0)) -
        float(payment.get("credit_used", 0)) -
        float(payment.get("credit_refunded", 0))
        for payment in PAYMENTS if payment["lease_id"] == lease_id
    )


def lease_payment_summary(lease, period=None, as_of=None, waive_late_fee=False):
    period = period or billing_period_for_date(TODAY, lease.get("payment_frequency", "Monthly"))
    as_of = date.fromisoformat(as_of) if isinstance(as_of, str) else as_of or TODAY
    period_paid = sum(
        float(payment.get("applied_amount", payment["amount"]))
        for payment in PAYMENTS
        if payment["lease_id"] == lease["id"] and payment.get("period") == period
    )
    breakdown = lease_period_charge_breakdown(lease, period)
    base_due = sum(breakdown.values())
    late_fee = _late_payment_penalty(lease, period, as_of)
    late_fee_charged = 0.0 if waive_late_fee else late_fee
    due = base_due + late_fee_charged
    credit = max(lease_credit_balance(lease["id"]), 0)
    configuration = _policy_config_for_lease(lease)
    due_date = _period_due_date(lease, period)
    return {
        "period": period,
        **breakdown,
        "base_amount_due": round(base_due, 2),
        "late_fee_due": round(late_fee, 2),
        "late_fee_waived": bool(waive_late_fee and late_fee > 0),
        "due_date": due_date.isoformat(),
        "amount_due": round(due, 2),
        "paid_for_period": round(period_paid, 2),
        "credit_balance": round(credit, 2),
        "remaining_due": round(max(due - period_paid - credit, 0), 2),
        "partial_payments_allowed": bool(configuration.get("payment_rules", {}).get("partial_payments", True)),
        "overpayments_allowed": bool(configuration.get("payment_rules", {}).get("allow_overpayments", True)),
        "overpayment_action": configuration.get("payment_rules", {}).get("overpayment_action", "carry"),
    }


def lease_deposit_summary(lease):
    snapshot = _property_lease_snapshot(lease)
    deposit_due = float(snapshot.deposit_due if snapshot else lease.get("deposit", 0) or 0)
    deposit_paid = sum(
        float(payment.get("applied_amount", payment.get("amount", 0)) or 0)
        for payment in PAYMENTS
        if payment.get("lease_id") == lease["id"] and payment.get("type") == "deposit"
    )
    config = _policy_config_for_lease(lease).get("deposit", {})
    try:
        start_date = date.fromisoformat(str(lease.get("start_date"))[:10])
    except (TypeError, ValueError):
        start_date = TODAY
    due_date = (
        start_date + timedelta(days=int(config.get("deadline_days", 0)))
        if config.get("due_timing") == "within_days" else start_date
    )
    return {
        "period": f"deposit:{lease['id']}",
        "payment_type": "deposit",
        "base_amount_due": round(deposit_due, 2),
        "amount_due": round(deposit_due, 2),
        "paid_for_period": round(deposit_paid, 2),
        "credit_balance": 0,
        "remaining_due": round(max(deposit_due - deposit_paid, 0), 2),
        "due_date": due_date.isoformat(),
        "late_fee_due": 0,
        "partial_payments_allowed": bool(_policy_config_for_lease(lease).get("payment_rules", {}).get("partial_payments", True)),
        "overpayments_allowed": bool(_policy_config_for_lease(lease).get("payment_rules", {}).get("allow_overpayments", True)),
    }


def aggregate_for_units(unit_list):
    total_units = len(unit_list)
    occupied = [u for u in unit_list if u["status"] == "occupied"]
    vacant = [u for u in unit_list if u["status"] in ("vacant", "available")]
    unit_ids = {u["id"] for u in unit_list}

    expected_rent = sum(u["rent"] + unit_expense_total(u) for u in occupied)
    tenant_ids = set()
    collected = 0
    for lease in LEASES:
        if lease["unit_id"] not in unit_ids or lease["status"] not in ("active", "expiring_soon"):
            continue
        tenant_ids.add(lease["tenant_id"])
        collected += sum(p.get("applied_amount", p["amount"]) for p in PAYMENTS if p["lease_id"] == lease["id"])

    outstanding = max(expected_rent - collected, 0)
    expenses_total = sum(e["amount"] for e in EXPENSES if e["unit_id"] in unit_ids or
                          (e["unit_id"] is None and e.get("property_id") in {u["property_id"] for u in unit_list}))
    # Avoid double counting property-level (unit_id None) expenses across many units of the
    # same property: dedupe by expense id at the property scope instead.
    property_ids_in_scope = {u["property_id"] for u in unit_list}
    expense_ids_seen = set()
    expenses_total = 0
    for e in EXPENSES:
        if e["unit_id"] in unit_ids or (e["unit_id"] is None and e["property_id"] in property_ids_in_scope):
            if e["id"] not in expense_ids_seen:
                expense_ids_seen.add(e["id"])
                expenses_total += recurring_monthly_amount(e)

    maintenance_open = len([m for m in MAINTENANCE if m["unit_id"] in unit_ids and m["status"] != "completed"])
    leases_expiring = len([l for l in LEASES if l["unit_id"] in unit_ids and l["status"] == "expiring_soon"])

    occupancy_rate = round((len(occupied) / total_units) * 100, 1) if total_units else 0.0

    return {
        "units": total_units,
        "occupied": len(occupied),
        "vacant": len(vacant),
        "occupancy_rate": occupancy_rate,
        "tenants": len(tenant_ids),
        "expected_rent": expected_rent,
        "collected_rent": collected,
        "outstanding_rent": outstanding,
        "expenses": expenses_total,
        "net_income": collected - expenses_total,
        "maintenance_open": maintenance_open,
        "leases_expiring": leases_expiring,
    }


def serialize_unit(u, include_relations=True):
    out = dict(u)
    out["included_expenses"] = [
        {
            "id": expense["id"], "category": expense["category"], "amount": expense["amount"],
            "frequency": expense.get("frequency", "Monthly"), "monthly_amount": recurring_monthly_amount(expense),
        }
        for expense in EXPENSES if expense_applies_to_unit(expense, u)
    ]
    out["expense_total_monthly"] = round(unit_expense_total(u), 2)
    out["effective_rent"] = round(float(u["rent"]) + out["expense_total_monthly"], 2)
    if include_relations:
        building = get_building(u["building_id"])
        prop = get_property(u["property_id"])
        lease = get_active_lease_for_unit(u["id"])
        tenant = get_tenant(lease["tenant_id"]) if lease else None
        out["building_name"] = building["name"] if building else None
        out["property_name"] = prop["name"] if prop else None
        out["current_lease_id"] = lease["id"] if lease else None
        out["current_tenant_id"] = tenant["id"] if tenant else None
        out["current_tenant_name"] = tenant["name"] if tenant else None
    return out


def serialize_property_card(p):
    units = units_for_property(p["id"])
    agg = aggregate_for_units(units)
    out = dict(p)
    out["buildings"] = len(buildings_for_property(p["id"]))
    out.update(agg)
    return out


# ---------------------------------------------------------------------------
# PAGE ROUTE
# ---------------------------------------------------------------------------

@real_estate_bp.route("/", methods=["GET"])
def real_estate_page():
    module = Module.query.filter(Module.name.ilike("%property%")).first()
    user = g.property_management_user
    return render_template(
        "real_estate.html",
        organization=ORGANIZATION,
        can_add_property=bool(module and _can_access_property_request(
            user, module.id, "property.properties.create", None
        )),
        can_view_people=bool(module and _can_access_property_request(
            user, module.id, "people.view", None
        )),
    )


# ---------------------------------------------------------------------------
# REFERENCE DATA
# ---------------------------------------------------------------------------

@real_estate_bp.route("/api/meta", methods=["GET"])
def api_meta():
    return success({
        "property_types": PROPERTY_TYPES,
        "unit_types": UNIT_TYPES,
        "unit_statuses": UNIT_STATUSES,
        "payment_frequencies": PAYMENT_FREQUENCIES,
        "payment_methods": PAYMENT_METHODS,
        "lease_statuses": LEASE_STATUSES,
        "maintenance_priorities": MAINTENANCE_PRIORITIES,
        "maintenance_statuses": MAINTENANCE_STATUSES,
        "expense_categories": EXPENSE_CATEGORIES,
        "expense_frequencies": EXPENSE_FREQUENCIES,
        "today": TODAY.isoformat(),
        "utility_types": UTILITY_TYPES,
        "staff_roles": STAFF_ROLES,
    })


@real_estate_bp.route("/api/staff", methods=["GET"])
def api_staff():
    module = Module.query.filter(Module.name.ilike("%property%")).first()
    allowed_property_ids = _visible_property_ids(
        g.property_management_user, module.id, "people.view"
    ) if module else set()
    branch_ids = {
        property_row.branch_id
        for property_row in Property.query.filter(
            Property.organization_id == g.property_management_organization.id,
            Property.id.in_(allowed_property_ids),
        ).all()
    } if allowed_property_ids else set()
    employees = Employee.query.filter_by(
        organization_id=g.property_management_organization.id
    ).filter(Employee.branch_id.in_(branch_ids)).order_by(Employee.full_name).all() if branch_ids else []
    return success([
        {
            "id": str(employee.id),
            "name": employee.full_name,
            "role": "Staff",
            "scope_property_ids": None,
        }
        for employee in employees
    ])


# ---------------------------------------------------------------------------
# PROPERTIES
# ---------------------------------------------------------------------------

@real_estate_bp.route("/api/properties", methods=["GET"])
def api_list_properties():
    q = request.args.get("q", "").strip().lower()
    status = request.args.get("status", "active")

    allowed_property_ids = _visible_property_ids_for_current_request(
        "property.properties.view"
    )
    results = [
        property_data for property_data in PROPERTIES
        if _property_id_from_key(property_data["id"]) in allowed_property_ids
    ]
    if status and status != "all":
        results = [p for p in results if p["status"] == status]
    if q:
        results = [p for p in results if q in p["name"].lower() or q in p["address"].lower()]

    return success([serialize_property_card(p) for p in results])


@real_estate_bp.route("/api/properties/<property_id>", methods=["GET"])
def api_get_property(property_id):
    p = get_property(property_id)
    if not p:
        return error("Property not found.", 404)
    out = serialize_property_card(p)
    property_row = g.property_management_rows["properties"].get(property_id)
    if property_row is not None:
        out["ui_permissions"] = _property_ui_permissions(property_row.id)
    return success(out)


@real_estate_bp.route("/api/properties/<property_id>/policies", methods=["GET", "PUT"])
def api_property_policies(property_id):
    property_row, policy = _property_policy_row(property_id)
    if property_row is None:
        return error("Property not found.", 404)

    if request.method == "GET":
        if policy is None:
            policy = PropertyPolicy(
                property_id=property_row.id,
                configuration=deepcopy(DEFAULT_PROPERTY_POLICIES),
                is_configured=False,
            )
            db.session.add(policy)
            db.session.commit()
        active_lease_count = PropertyLease.query.filter(
            PropertyLease.property_id == property_row.id,
            PropertyLease.status.in_(("active", "expiring_soon")),
        ).count()
        stk_credentials = StkPushConfiguration.query.filter_by(
            property_id=property_row.id
        ).first()
        return success({
            "configured": policy.is_configured,
            "configuration": policy.configuration or deepcopy(DEFAULT_PROPERTY_POLICIES),
            "stk_credentials": _stk_credentials_json(stk_credentials),
            "active_lease_count": active_lease_count,
        })

    payload = request.get_json(silent=True) or {}
    try:
        configuration = _policy_config_for_write(payload)
        stk_credentials = _save_stk_credentials(
            property_row.id,
            payload,
            bool(configuration.get("stk_push", {}).get("enabled")),
        )
    except CredentialStorageUnavailable as exc:
        return error(str(exc), 503)
    except ValueError as exc:
        return error(str(exc), 422)
    old_configuration = (
        policy.configuration if policy and isinstance(policy.configuration, dict)
        else deepcopy(DEFAULT_PROPERTY_POLICIES)
    )
    active_leases = PropertyLease.query.filter(
        PropertyLease.property_id == property_row.id,
        PropertyLease.status.in_(("active", "expiring_soon")),
    ).all()
    changed = configuration != old_configuration
    prior_lease_terms = deepcopy(old_configuration)
    updated_lease_terms = deepcopy(configuration)
    prior_lease_terms.pop("stk_push", None)
    updated_lease_terms.pop("stk_push", None)
    lease_terms_changed = prior_lease_terms != updated_lease_terms
    apply_scope = payload.get("apply_scope")
    if active_leases and lease_terms_changed and apply_scope not in {"future_only", "current_and_future"}:
        return error("Choose whether these policy changes apply to current leases or only future leases.", 409)
    if apply_scope not in {None, "future_only", "current_and_future"}:
        return error("Choose a valid policy application scope.", 422)
    if active_leases and lease_terms_changed and apply_scope == "current_and_future":
        maximum_occupants = configuration["occupancy"].get("maximum_occupants")
        if maximum_occupants is not None:
            over_limit = any(
                int(lease.occupant_count or 1) > int(maximum_occupants)
                for lease in active_leases
            )
            if over_limit:
                return error(
                    "The new occupant limit is below the current occupants on an active lease. "
                    "Adjust the occupancy first or apply this policy to future leases only.",
                    409,
                )
        duration_months = configuration["lease_terms"].get("duration_months")
        if duration_months:
            for lease in active_leases:
                if lease.start_date and _lease_end_date_for_duration(
                    lease.start_date, duration_months
                ) < TODAY:
                    return error(
                        "The new lease duration would end an active lease in the past. "
                        "Apply this policy to future leases only or choose a longer duration.",
                        409,
                    )

    # Freeze the prior terms for existing leases before replacing the property
    # defaults. This also protects older leases that predate snapshots.
    for lease_row in active_leases if lease_terms_changed else ():
        snapshot = PropertyLeasePolicySnapshot.query.filter_by(lease_id=lease_row.id).first()
        if snapshot is None:
            prior_configuration = deepcopy(old_configuration)
            prior_configuration["legacy_terms_snapshot"] = True
            snapshot = PropertyLeasePolicySnapshot(
                lease_id=lease_row.id,
                deposit_due=float(lease_row.deposit or 0),
                initial_total_due=float(lease_row.deposit or 0),
                configuration_snapshot=prior_configuration,
            )
            db.session.add(snapshot)
        if apply_scope == "current_and_future" and lease_terms_changed:
            snapshot.configuration_snapshot = deepcopy(configuration)
            # Agreed initial charges and the payment ledger remain historical;
            # only current obligations change by this explicit choice.
        if apply_scope == "current_and_future" and lease_terms_changed:
            schedule = configuration["rent_schedule"]
            previous_frequency = lease_row.payment_frequency or "Monthly"
            monthly_equivalent = float(lease_row.rent or 0) / _period_multiplier(previous_frequency)
            if previous_frequency != schedule["frequency"]:
                lease_row.rent = round(monthly_equivalent * _period_multiplier(schedule["frequency"]), 2)
            lease_row.payment_frequency = schedule["frequency"]
            lease_row.payment_due_day = schedule["due_day"]
            lease_row.grace_period_days = schedule["grace_period_days"]
            lease_row.notice_period_days = configuration["lease_terms"]["termination_notice_days"]
            lease_row.deposit = _deposit_amount_for_monthly_rent(
                monthly_equivalent, configuration["deposit"]
            )
            snapshot.deposit_due = lease_row.deposit
            duration_months = configuration["lease_terms"].get("duration_months")
            if duration_months and lease_row.start_date:
                lease_row.end_date = _lease_end_date_for_duration(
                    lease_row.start_date, duration_months
                )

    if policy is None:
        policy = PropertyPolicy(property_id=property_row.id)
        db.session.add(policy)
    policy.configuration = configuration
    policy.is_configured = True
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save property policies.")
        return error("Property policies could not be saved. Please try again.", 500)
    return success({
        "configured": True,
        "configuration": configuration,
        "stk_credentials": _stk_credentials_json(stk_credentials),
        "active_lease_count": len(active_leases),
        "apply_scope": apply_scope or "future_only",
    }, "Property policies saved.")


@real_estate_bp.route("/api/properties/<property_id>/payment-options", methods=["GET"])
def api_property_payment_options(property_id):
    property_row, policy = _property_policy_row(property_id)
    if property_row is None:
        return error("Property not found.", 404)
    if policy is None or not policy.is_configured:
        return error("Property payment information has not been configured.", 409)
    configuration = policy.configuration or deepcopy(DEFAULT_PROPERTY_POLICIES)
    manual = configuration.get("manual_methods", [])
    visible_methods = [
        {key: value for key, value in method.items() if key not in ("enabled", "id")}
        | {"id": method.get("id"), "type": "manual"}
        for method in manual
        if method.get("enabled")
    ] if configuration.get("mobile_app", {}).get("show_manual_payment_instructions") else []
    return success({
        "property_name": property_row.name,
        "manual_methods": visible_methods,
        "stk_push": {
            "enabled": bool(
                configuration.get("stk_push", {}).get("enabled")
                and StkPushConfiguration.query.filter_by(
                    property_id=property_row.id, enabled=True
                ).first()
            ),
            "message": configuration.get("stk_push", {}).get("message", ""),
            "type": "automated",
        },
    })


def validate_property_manager_id(value):
    if value in (None, ""):
        return None, None
    try:
        employee_id = int(value)
    except (TypeError, ValueError):
        return None, error("Choose a valid property manager.")
    employee = Employee.query.filter_by(
        id=employee_id,
        organization_id=g.property_management_organization.id,
    ).first()
    if employee is None:
        return None, error("The selected property manager is not in this organization.")
    return str(employee.id), None


@real_estate_bp.route("/api/properties", methods=["POST"])
def api_create_property():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    ptype = payload.get("type")
    address = (payload.get("address") or "").strip()

    if not name or not ptype or not address:
        return error("Name, type and address/location are required.")
    if ptype not in PROPERTY_TYPES:
        return error("Unknown property type.")
    manager_id, manager_error = validate_property_manager_id(payload.get("manager_id"))
    if manager_error:
        return manager_error

    new_id = f"prop-{uuid.uuid4().hex[:8]}"
    prop = {
        "id": new_id, "name": name, "type": ptype, "address": address,
        "latitude": payload.get("latitude"), "longitude": payload.get("longitude"),
        "description": payload.get("description"), "image": payload.get("image"),
        "images": [], "viewing_image": None,
        "status": "active", "manager_id": manager_id,
    }
    PROPERTIES.append(prop)
    return success(serialize_property_card(prop), "Property added.")


@real_estate_bp.route("/api/properties/<property_id>", methods=["PUT"])
def api_update_property(property_id):
    p = get_property(property_id)
    if not p:
        return error("Property not found.", 404)
    payload = request.get_json(silent=True) or {}
    if "type" in payload and payload["type"] not in PROPERTY_TYPES:
        return error("Unknown property type.")
    if "manager_id" in payload:
        manager_id, manager_error = validate_property_manager_id(payload["manager_id"])
        if manager_error:
            return manager_error
        payload["manager_id"] = manager_id
    for field in ["name", "type", "address", "latitude", "longitude", "description",
                  "image", "manager_id", "status"]:
        if field in payload:
            p[field] = payload[field]
    return success(serialize_property_card(p), "Property updated.")


@real_estate_bp.route("/api/properties/<property_id>", methods=["DELETE"])
def api_archive_property(property_id):
    """Soft-delete a property so its records remain available for recovery."""
    p = get_property(property_id)
    if not p:
        return error("Property not found.", 404)
    p["status"] = "archived"
    p["archived_at"] = datetime.utcnow().isoformat()
    result = serialize_property_card(p)
    hook_errors = emit_lifecycle_event("property.archived", {"property": result})
    return success({"property": result, "hook_errors": hook_errors}, "Property archived.")


@real_estate_bp.route("/api/properties/<property_id>/restore", methods=["POST"])
def api_restore_property(property_id):
    prop = get_property(property_id)
    if not prop:
        return error("Property not found.", 404)
    if prop["status"] != "archived":
        return error("Only archived properties can be restored.")
    prop["status"] = "active"
    prop.pop("archived_at", None)
    result = serialize_property_card(prop)
    hook_errors = emit_lifecycle_event("property.restored", {"property": result})
    return success({"property": result, "hook_errors": hook_errors}, "Property restored.")


def delete_uploaded_images(image_urls):
    upload_root = (Path(current_app.root_path) / "static" / "real_estate" / "uploads").resolve()
    url_prefix = urlparse(url_for("real_estate.static", filename="")).path.rstrip("/") + "/"
    failures = []
    for image_url in set(image_urls):
        image_path = urlparse(str(image_url)).path
        if not image_path.startswith(url_prefix):
            continue
        relative_path = image_path[len(url_prefix):]
        target = (upload_root.parent / relative_path).resolve()
        try:
            target.relative_to(upload_root)
        except ValueError:
            current_app.logger.warning("Skipping property image outside the upload directory.")
            continue
        if not target.is_file():
            continue
        try:
            target.unlink()
        except OSError as exc:
            current_app.logger.exception("Unable to remove property image during permanent deletion.")
            failures.append(str(exc))
    return failures


@real_estate_bp.route("/api/properties/<property_id>/permanent", methods=["DELETE"])
def api_permanently_delete_property(property_id):
    prop = get_property(property_id)
    if not prop:
        return error("Property not found.", 404)
    if prop["status"] != "archived":
        return error("Archive the property before permanently deleting it.")

    property_units = units_for_property(property_id)
    unit_ids = {unit["id"] for unit in property_units}
    property_buildings = buildings_for_property(property_id)
    building_ids = {building["id"] for building in property_buildings}
    property_leases = [lease for lease in LEASES if lease["property_id"] == property_id]
    lease_ids = {lease["id"] for lease in property_leases}
    tenant_ids = {lease["tenant_id"] for lease in property_leases}
    image_urls = [image.get("url") for image in prop.get("images", []) if image.get("url")]
    image_urls.extend([prop.get("image"), prop.get("viewing_image")])
    for unit in property_units:
        image_urls.extend(unit.get("images", []))

    image_failures = delete_uploaded_images(image_urls)
    PROPERTIES.remove(prop)
    BUILDINGS[:] = [building for building in BUILDINGS if building["id"] not in building_ids]
    UNITS[:] = [unit for unit in UNITS if unit["id"] not in unit_ids]
    LEASES[:] = [lease for lease in LEASES if lease["id"] not in lease_ids]
    PAYMENTS[:] = [payment for payment in PAYMENTS if payment["lease_id"] not in lease_ids]
    MAINTENANCE[:] = [record for record in MAINTENANCE if record["property_id"] != property_id]
    EXPENSES[:] = [expense for expense in EXPENSES if expense["property_id"] != property_id]
    UTILITIES[:] = [utility for utility in UTILITIES if utility["property_id"] != property_id]
    remaining_tenant_ids = {lease["tenant_id"] for lease in LEASES}
    TENANTS[:] = [
        tenant for tenant in TENANTS
        if tenant["id"] not in tenant_ids or tenant["id"] in remaining_tenant_ids
    ]
    hook_errors = emit_lifecycle_event("property.permanently_deleted", {
        "property_id": property_id,
        "deleted_unit_ids": sorted(unit_ids),
        "deleted_building_ids": sorted(building_ids),
        "deleted_lease_ids": sorted(lease_ids),
        "image_cleanup_errors": image_failures,
    })
    return success({
        "property_id": property_id,
        "deleted_units": len(unit_ids),
        "deleted_buildings": len(building_ids),
        "deleted_leases": len(lease_ids),
        "image_cleanup_errors": image_failures,
        "hook_errors": hook_errors,
    }, "Property and its contained records permanently deleted.")


@real_estate_bp.route("/api/properties/<property_id>/images", methods=["POST"])
def api_upload_property_images(property_id):
    prop = get_property(property_id)
    if not prop:
        return error("Property not found.", 404)
    try:
        images = save_image_uploads(request.files.getlist("images"), "properties", property_id)
    except ValueError as exc:
        return error(str(exc))
    if not images:
        return error("Choose at least one image to upload.")

    prop.setdefault("images", []).extend(images)
    if not prop.get("viewing_image"):
        prop["viewing_image"] = images[0]["url"]
    prop["image"] = prop["viewing_image"]
    return success(serialize_property_card(prop), "Property images uploaded.")


@real_estate_bp.route("/api/properties/<property_id>/viewing-image", methods=["PUT"])
def api_set_property_viewing_image(property_id):
    prop = get_property(property_id)
    if not prop:
        return error("Property not found.", 404)
    payload = request.get_json(silent=True) or {}
    image_id = payload.get("image_id")
    image = next((item for item in prop.get("images", []) if item["id"] == image_id), None)
    if not image:
        return error("Choose an image uploaded for this property.")
    prop["viewing_image"] = image["url"]
    prop["image"] = image["url"]
    return success(serialize_property_card(prop), "Default viewing image updated.")


# ---------------------------------------------------------------------------
# BUILDINGS
# ---------------------------------------------------------------------------

@real_estate_bp.route("/api/properties/<property_id>/buildings", methods=["GET"])
def api_list_buildings(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    out = []
    for b in buildings_for_property(property_id):
        units = units_for_building(b["id"])
        agg = aggregate_for_units(units)
        row = dict(b)
        row.update(agg)
        out.append(row)
    return success(out)


@real_estate_bp.route("/api/properties/<property_id>/buildings", methods=["POST"])
def api_create_building(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return error("Building name is required.")
    try:
        floors = int(payload.get("floors") or 1)
        units_per_floor = int(payload.get("units_per_floor") or 4)
    except (TypeError, ValueError):
        return error("Floors and units per floor must be whole numbers.")
    unit_type = payload.get("unit_type") or "1 Bedroom"
    if floors < 1 or units_per_floor < 1 or floors * units_per_floor > 500:
        return error("A block must generate between 1 and 500 units.")
    if unit_type not in UNIT_TYPES:
        return error("Choose a valid unit type for this block.")

    new_id = f"bld-{uuid.uuid4().hex[:8]}"
    building = {
        "id": new_id, "property_id": property_id, "name": name,
        "floors": floors, "status": "active",
    }
    BUILDINGS.append(building)
    unit_type_prefix = (payload.get("prefix") or name[:1]).strip().upper()[:3]
    try:
        rent = float(payload.get("rent") or _rent_for_type(unit_type))
        if rent < 0:
            raise ValueError
    except (TypeError, ValueError):
        BUILDINGS.remove(building)
        return error("Monthly rent must be a non-negative number.")

    created_units = []
    for floor in range(1, floors + 1):
        for slot in range(1, units_per_floor + 1):
            unit_number = f"{unit_type_prefix}{floor}0{slot}"
            unit_id = f"unit-{uuid.uuid4().hex[:8]}"
            unit = {
                "id": unit_id, "building_id": new_id, "property_id": property_id,
                "unit_number": unit_number, "floor": floor, "unit_type": unit_type,
                "bedrooms": 0 if unit_type in ("Office", "Shop", "Warehouse", "Studio") else int(unit_type[0]),
                "bathrooms": 1 if unit_type in ("Studio", "1 Bedroom", "Office", "Shop") else 2,
                "size_sqm": None, "rent": rent, "deposit": rent * 2, "service_charge": 0,
                "payment_frequency": "Monthly", "payment_due_day": 5,
                "status": "vacant", "parking_spaces": 0,
                "meter_electricity": None, "meter_water": None, "images": [], "notes": None,
            }
            UNITS.append(unit)
            created_units.append(unit)
    return success({"building": building, "units": [serialize_unit(unit) for unit in created_units]}, "Block and units added.")


# ---------------------------------------------------------------------------
# UNITS
# ---------------------------------------------------------------------------

@real_estate_bp.route("/api/buildings/<building_id>/units", methods=["GET"])
def api_list_units(building_id):
    building = get_building(building_id)
    if not building:
        return error("Building not found.", 404)
    return success([serialize_unit(u) for u in units_for_building(building_id)])


@real_estate_bp.route("/api/properties/<property_id>/units", methods=["GET"])
def api_list_units_for_property(property_id):
    """Convenience endpoint: all units across every building in a property,
    with optional status filter — used by the property workspace 'Units' tab."""
    if not get_property(property_id):
        return error("Property not found.", 404)
    status = request.args.get("status")
    units = units_for_property(property_id)
    if status and status != "all":
        units = [u for u in units if u["status"] == status]
    return success([serialize_unit(u) for u in units])


@real_estate_bp.route("/api/properties/<property_id>/units", methods=["POST"])
def api_create_standalone_unit(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    payload = request.get_json(silent=True) or {}
    unit_number = (payload.get("unit_number") or "").strip()
    unit_type = payload.get("unit_type")
    if not unit_number or not unit_type:
        return error("Each unit needs a unit_number and unit_type.")
    if unit_type not in UNIT_TYPES:
        return error(f"Unknown unit type: {unit_type}.")

    try:
        supplied_rent = payload.get("rent")
        rent = float(_rent_for_type(unit_type) if supplied_rent in (None, "") else supplied_rent)
    except (TypeError, ValueError):
        return error("Monthly rent must be a non-negative number.")
    if not math.isfinite(rent) or rent < 0:
        return error("Monthly rent must be a non-negative number.")
    unit = {
        "id": f"unit-{uuid.uuid4().hex[:8]}", "building_id": None, "property_id": property_id,
        "unit_number": unit_number, "floor": payload.get("floor") or 1, "unit_type": unit_type,
        "bedrooms": payload.get("bedrooms") or 0, "bathrooms": payload.get("bathrooms") or 1,
        "size_sqm": payload.get("size_sqm"), "rent": rent, "deposit": payload.get("deposit") or rent * 2,
        "service_charge": payload.get("service_charge") or 0,
        "payment_frequency": payload.get("payment_frequency") or "Monthly",
        "payment_due_day": payload.get("payment_due_day") or 5,
        "status": "vacant", "parking_spaces": payload.get("parking_spaces") or 0,
        "meter_electricity": payload.get("meter_electricity"), "meter_water": payload.get("meter_water"),
        "images": [], "notes": payload.get("notes"),
    }
    UNITS.append(unit)
    return success([serialize_unit(unit)], "Standalone unit added.")


@real_estate_bp.route("/api/buildings/<building_id>/units/generate-numbers", methods=["POST"])
def api_generate_unit_numbers(building_id):
    """Suggests unit numbers from floors/units-per-floor/prefix (spec section
    11). Returns suggestions only — nothing is saved until the user submits
    the (editable) list via POST /units."""
    building = get_building(building_id)
    if not building:
        return error("Building not found.", 404)
    payload = request.get_json(silent=True) or {}
    floors = int(payload.get("floors") or building["floors"] or 1)
    units_per_floor = int(payload.get("units_per_floor") or 4)
    prefix = (payload.get("prefix") or building["name"][:1]).upper()

    suggestions = []
    for floor in range(1, floors + 1):
        for slot in range(1, units_per_floor + 1):
            suggestions.append(f"{prefix}{floor}0{slot}")
    return success(suggestions)


@real_estate_bp.route("/api/buildings/<building_id>/units", methods=["POST"])
def api_create_units(building_id):
    """Accepts either a single unit payload or {"units": [...]} for bulk
    creation after unit-number generation (spec section 11)."""
    building = get_building(building_id)
    if not building:
        return error("Building not found.", 404)
    payload = request.get_json(silent=True) or {}
    entries = payload.get("units") if "units" in payload else [payload]
    if not entries:
        return error("No units supplied.")

    created = []
    for entry in entries:
        unit_number = (entry.get("unit_number") or "").strip()
        unit_type = entry.get("unit_type")
        if not unit_number or not unit_type:
            return error("Each unit needs a unit_number and unit_type.")
        if unit_type not in UNIT_TYPES:
            return error(f"Unknown unit type: {unit_type}.")

        new_id = f"unit-{uuid.uuid4().hex[:8]}"
        rent = entry.get("rent") or _rent_for_type(unit_type)
        unit = {
            "id": new_id, "building_id": building_id, "property_id": building["property_id"],
            "unit_number": unit_number, "floor": entry.get("floor") or 1, "unit_type": unit_type,
            "bedrooms": entry.get("bedrooms") or 0, "bathrooms": entry.get("bathrooms") or 1,
            "size_sqm": entry.get("size_sqm"), "rent": rent, "deposit": entry.get("deposit") or rent * 2,
            "service_charge": entry.get("service_charge") or 0,
            "payment_frequency": entry.get("payment_frequency") or "Monthly",
            "payment_due_day": entry.get("payment_due_day") or 5,
            "status": "vacant", "parking_spaces": entry.get("parking_spaces") or 0,
            "meter_electricity": entry.get("meter_electricity"), "meter_water": entry.get("meter_water"),
            "images": [], "notes": entry.get("notes"),
        }
        UNITS.append(unit)
        created.append(unit)

    return success([serialize_unit(u) for u in created], f"{len(created)} unit(s) added.")


@real_estate_bp.route("/api/units/<unit_id>/images", methods=["POST"])
def api_upload_unit_images(unit_id):
    unit = get_unit(unit_id)
    if not unit:
        return error("Unit not found.", 404)
    try:
        images = save_image_uploads(request.files.getlist("images"), "units", unit_id)
    except ValueError as exc:
        return error(str(exc))
    if not images:
        return error("Choose at least one image to upload.")
    unit.setdefault("images", []).extend(image["url"] for image in images)
    return success(serialize_unit(unit), "Unit images uploaded.")


@real_estate_bp.route("/api/units/<unit_id>", methods=["GET"])
def api_get_unit(unit_id):
    u = get_unit(unit_id)
    if not u:
        return error("Unit not found.", 404)
    out = serialize_unit(u)
    unit_row = g.property_management_rows["units"].get(unit_id)
    out["can_manage"] = bool(unit_row and _can_access_property_request(
        g.property_management_user,
        g.property_management_module.id,
        "property.units.manage",
        unit_row.property_id,
    ))
    lease = get_active_lease_for_unit(unit_id)
    out["current_lease"] = lease
    out["lease_history"] = leases_for_unit_history(unit_id)
    out["maintenance"] = [m for m in MAINTENANCE if m["unit_id"] == unit_id]
    out["utilities"] = [ut for ut in UTILITIES if ut["unit_id"] == unit_id]
    if lease:
        out["payments"] = payments_for_lease(lease["id"])
        paid = sum(p["amount"] for p in out["payments"] if p["period"] == TODAY.strftime("%B %Y"))
        out["outstanding_balance"] = max(lease["rent"] - paid, 0)
    else:
        out["payments"] = []
        out["outstanding_balance"] = 0
    return success(out)


@real_estate_bp.route("/api/units/<unit_id>", methods=["PUT"])
def api_update_unit(unit_id):
    u = get_unit(unit_id)
    if not u:
        return error("Unit not found.", 404)
    payload = request.get_json(silent=True) or {}
    if "unit_type" in payload and payload["unit_type"] not in UNIT_TYPES:
        return error("Unknown unit type.")
    if "status" in payload and payload["status"] not in UNIT_STATUSES:
        return error("Unknown unit status.")

    has_active_lease = get_active_lease_for_unit(unit_id) is not None
    financial_fields = {"rent", "deposit", "service_charge", "payment_frequency", "payment_due_day"}
    changing_financials = financial_fields.intersection(payload.keys())

    for field in ["unit_number", "floor", "unit_type", "bedrooms", "bathrooms", "size_sqm",
                  "rent", "deposit", "service_charge", "payment_frequency", "payment_due_day",
                  "status", "parking_spaces", "meter_electricity", "meter_water", "notes"]:
        if field in payload:
            u[field] = payload[field]

    out = serialize_unit(u)
    if has_active_lease and changing_financials:
        out["_notice"] = "This unit has an active lease — financial changes here do not retroactively change the signed lease terms."
    return success(out, "Unit updated.")


@real_estate_bp.route("/api/units/<unit_id>", methods=["DELETE"])
def api_delete_unit(unit_id):
    unit = get_unit(unit_id)
    if not unit:
        return error("Unit not found.", 404)

    unit_row = g.property_management_rows["units"].get(unit_id)
    if unit_row is None:
        return error("Unit not found.", 404)

    # Keep financial, tenancy, maintenance and customer-request history intact.
    # Units with any linked records must remain in place.
    has_lease_history = any(lease["unit_id"] == unit_id for lease in LEASES)
    has_expense_history = any(
        expense.get("unit_id") == unit_id
        or unit_id in {str(value) for value in (expense.get("unit_ids") or [])}
        or str(unit_row.id) in {str(value) for value in (expense.get("unit_ids") or [])}
        for expense in EXPENSES
    )
    has_maintenance_history = any(record.get("unit_id") == unit_id for record in MAINTENANCE)
    has_utility_history = any(record.get("unit_id") == unit_id for record in UTILITIES)
    has_customer_requests = PropertyAvailabilityRequest.query.filter_by(
        unit_id=unit_row.id
    ).first() is not None
    if any((
        has_lease_history,
        has_expense_history,
        has_maintenance_history,
        has_utility_history,
        has_customer_requests,
    )):
        return error(
            "This unit has lease, expense, maintenance, utility or customer request history and cannot be deleted.",
            409,
        )

    image_failures = delete_uploaded_images(unit.get("images", []))
    UNITS.remove(unit)
    return success({
        "unit_id": unit_id,
        "image_cleanup_errors": image_failures,
    }, "Unit deleted.")


# ---------------------------------------------------------------------------
# TENANT ASSIGNMENT / LEASE CREATION
# ---------------------------------------------------------------------------

@real_estate_bp.route("/api/units/<unit_id>/tenant", methods=["GET"])
def api_get_unit_tenant(unit_id):
    u = get_unit(unit_id)
    if not u:
        return error("Unit not found.", 404)
    tenant = get_current_tenant_for_unit(unit_id)
    if not tenant:
        return success(None, "This unit has no current tenant.")
    return success(tenant)


@real_estate_bp.route("/api/units/<unit_id>/lease", methods=["POST"])
def api_create_lease(unit_id):
    """Assign a tenant (new or existing) and create a lease in one step
    (spec section 41) — the unit's status flips to 'occupied' automatically
    rather than requiring a second manual update."""
    u = get_unit(unit_id)
    if not u:
        return error("Unit not found.", 404)
    payload = request.get_json(silent=True) or {}
    availability_request = None
    request_public_id = payload.get("availability_request_id")
    if request_public_id is not None:
        if not isinstance(request_public_id, str) or not request_public_id.strip():
            return error("The rental request reference is invalid.")
        unit_row = g.property_management_rows["units"].get(unit_id)
        availability_request = PropertyAvailabilityRequest.query.filter_by(
            public_id=request_public_id.strip()
        ).with_for_update().first()
        if (
            availability_request is None
            or availability_request.status != "available"
            or unit_row is None
            or availability_request.unit_id != unit_row.id
            or availability_request.property_id != unit_row.property_id
        ):
            return error("This rental request is no longer ready for this unit.", 409)
    if u.get("status") not in ("vacant", "available"):
        return error("Only a vacant unit can be assigned to a new tenant.", 409)
    if get_active_lease_for_unit(unit_id):
        return error("This unit already has an active lease.")

    _, property_policy = _property_policy_row(u["property_id"])
    if property_policy is None or not property_policy.is_configured:
        return error("Configure this property's policies before assigning a tenant.", 409)
    policy_configuration = property_policy.configuration or deepcopy(DEFAULT_PROPERTY_POLICIES)
    start_date = payload.get("start_date") or TODAY.isoformat()
    try:
        start_date_value = date.fromisoformat(str(start_date)[:10])
        rent_value = payload.get("rent") if "rent" in payload else u["rent"]
        monthly_rent = float(rent_value if rent_value not in (None, "") else 0)
    except (TypeError, ValueError):
        return error("Enter a valid lease start date and monthly rent.")
    if not math.isfinite(monthly_rent) or monthly_rent < 0:
        return error("Monthly rent must be zero or greater.")

    deposit_policy = policy_configuration.get("deposit", {})
    deposit_due = _deposit_amount_for_monthly_rent(monthly_rent, deposit_policy)

    first_month_policy = policy_configuration.get("mid_month_rent", {})
    rent_mode = first_month_policy.get("mode", "prorated_30_day")
    if rent_mode == "full_month":
        first_month_rent_due = monthly_rent
    elif rent_mode == "fixed_amount":
        first_month_rent_due = float(first_month_policy.get("fixed_amount") or 0)
    elif rent_mode == "no_rent":
        first_month_rent_due = 0
    elif rent_mode == "prorated_calendar_days":
        days_in_month = monthrange(start_date_value.year, start_date_value.month)[1]
        days_remaining = days_in_month - start_date_value.day + 1
        first_month_rent_due = monthly_rent * days_remaining / days_in_month
    else:
        days_remaining = min(30, monthrange(start_date_value.year, start_date_value.month)[1] - start_date_value.day + 1)
        # The policy uses a 30-day rent base and counts the move-in date.
        first_month_rent_due = monthly_rent / 30 * max(1, days_remaining)
    first_month_rent_due = round(first_month_rent_due, 2)

    schedule_policy = policy_configuration.get("rent_schedule", {})
    payment_frequency = schedule_policy.get("frequency", "Monthly")
    rent_per_period = round(monthly_rent * _period_multiplier(payment_frequency), 2)
    if first_month_policy.get("normal_rent_starts") == "lease_start":
        first_month_rent_due = rent_per_period
    elif payment_frequency in {"Daily", "Weekly"}:
        if rent_mode == "no_rent":
            first_month_rent_due = 0
        elif rent_mode == "fixed_amount":
            first_month_rent_due = float(first_month_policy.get("fixed_amount") or 0)
        elif rent_mode == "full_month":
            first_month_rent_due = rent_per_period
        else:
            days_remaining = 1 if payment_frequency == "Daily" else 7 - start_date_value.weekday()
            daily_base = monthly_rent / 30 if rent_mode == "prorated_30_day" else monthly_rent * 12 / 365
            first_month_rent_due = daily_base * days_remaining
    first_month_rent_due = round(first_month_rent_due, 2)
    lease_terms = policy_configuration.get("lease_terms", {})
    end_date = payload.get("end_date")
    if lease_terms.get("duration_months"):
        policy_end_date = _lease_end_date_for_duration(
            start_date_value, lease_terms["duration_months"]
        )
        if end_date:
            try:
                requested_end_date = date.fromisoformat(str(end_date)[:10])
            except ValueError:
                return error("Enter a valid lease end date.")
            if requested_end_date != policy_end_date:
                return error("The lease end date must match this property's configured lease duration.", 409)
        end_date = policy_end_date.isoformat()
    elif end_date:
        try:
            if date.fromisoformat(str(end_date)[:10]) <= start_date_value:
                return error("Lease end date must be after its start date.")
        except ValueError:
            return error("Enter a valid lease end date.")

    occupant_count = payload.get("occupant_count", 1)
    try:
        occupant_count = int(occupant_count)
    except (TypeError, ValueError):
        return error("Enter a valid number of occupants.")
    if occupant_count < 1 or occupant_count > 100:
        return error("Occupant count must be between 1 and 100.")
    maximum_occupants = policy_configuration.get("occupancy", {}).get("maximum_occupants")
    if maximum_occupants and occupant_count > int(maximum_occupants):
        return error(f"This property's policy allows up to {maximum_occupants} occupants for this unit.", 409)

    initial_total_due = round(first_month_rent_due + deposit_due + float(u.get("service_charge") or 0), 2)
    initial_payment = payload.get("move_in_payment") if isinstance(payload.get("move_in_payment"), dict) else {}
    first_rent_policy = policy_configuration.get("first_month_rent", {})
    requires_upfront = bool(
        first_rent_policy.get("required_before_occupation")
        or (first_month_rent_due > 0 and first_rent_policy.get("due_timing") == "before_occupation")
        or (deposit_due > 0 and deposit_policy.get("due_timing") == "before_occupation")
    )
    if requires_upfront:
        try:
            amount_collected = float(initial_payment.get("amount"))
        except (TypeError, ValueError):
            amount_collected = 0
        if (
            not math.isfinite(amount_collected)
            or amount_collected < initial_total_due
            or initial_payment.get("method") not in PAYMENT_METHODS
        ):
            return error("This property's policy requires the full move-in amount to be recorded before occupation.", 409)
        try:
            date.fromisoformat(initial_payment.get("date") or TODAY.isoformat())
        except (TypeError, ValueError):
            return error("Enter a valid move-in payment date.")

    tenant_id = None if availability_request is not None else payload.get("tenant_id")
    new_tenant = None

    # Reuse the customer record created by an earlier assignment attempt, if
    # this is the same requester. The request remains the source of truth for
    # their contact details; staff cannot accidentally assign a different
    # person from the customer queue.
    if not tenant_id and availability_request is not None:
        existing_requester = None
        if availability_request.requester_mobile_user_id is not None:
            existing_requester = PropertyTenant.query.filter_by(
                organization_id=g.property_management_user.organization_id,
                mobile_user_id=availability_request.requester_mobile_user_id,
            ).order_by(PropertyTenant.id.desc()).first()
        elif availability_request.requester_user_id is not None:
            existing_requester = PropertyTenant.query.filter_by(
                organization_id=g.property_management_user.organization_id,
                user_id=availability_request.requester_user_id,
            ).order_by(PropertyTenant.id.desc()).first()
        if existing_requester is None:
            existing_requester = PropertyTenant.query.filter_by(
                organization_id=g.property_management_user.organization_id,
                email=availability_request.requester_email,
                phone=availability_request.requester_phone,
                user_id=None,
                mobile_user_id=None,
            ).order_by(PropertyTenant.id.desc()).first()
        if (
            existing_requester is not None
            and existing_requester.user_id in (None, availability_request.requester_user_id)
            and existing_requester.mobile_user_id in (None, availability_request.requester_mobile_user_id)
        ):
            tenant_id = existing_requester.public_id or f"tenant-{existing_requester.id}"

    if not tenant_id:
        name = (
            availability_request.requester_name
            if availability_request is not None
            else (payload.get("tenant_name") or "").strip()
        )
        phone = (
            availability_request.requester_phone
            if availability_request is not None
            else (payload.get("tenant_phone") or "").strip()
        )
        if not name or not phone:
            return error("Provide an existing tenant_id, or tenant_name and tenant_phone for a new tenant.")
        tenant_id = f"tenant-{uuid.uuid4().hex[:8]}"
        tenant_number = f"TEN-{uuid.uuid4().hex[:10].upper()}"
        new_tenant = {
            "id": tenant_id, "name": name, "phone": phone,
            "email": availability_request.requester_email if availability_request is not None else payload.get("tenant_email"),
            "id_number": payload.get("tenant_id_number"),
            "tenant_number": tenant_number,
            "unit_reference": f"{u['property_id']} / {u['unit_number']}",
            "invitation_code": secrets.token_urlsafe(24),
            "user_id": None,
            "mobile_user_id": None,
            "emergency_contact": payload.get("emergency_contact"), "employer": payload.get("employer"),
            "status": "active",
        }
    elif not get_tenant(tenant_id):
        return error("Tenant not found.")

    tenant = new_tenant or get_tenant(tenant_id)
    if tenant:
        tenant["unit_reference"] = f"{u['property_id']} / {u['unit_number']}"
        if availability_request is not None:
            tenant["name"] = availability_request.requester_name
            tenant["phone"] = availability_request.requester_phone
            tenant["email"] = availability_request.requester_email
            tenant["mobile_user_id"] = availability_request.requester_mobile_user_id
            tenant["user_id"] = availability_request.requester_user_id
            tenant["status"] = "active"
            tenant["archived_at"] = None
        tenant.setdefault("tenant_number", f"TEN-{uuid.uuid4().hex[:10].upper()}")
        tenant["invitation_code"] = secrets.token_urlsafe(24)
        try:
            persist_tenant_account(tenant)
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Unable to persist the property tenant account link.")
            return error("Tenant details could not be linked to the UOMS account. Please try again.", 500)
        if new_tenant:
            TENANTS.append(tenant)

    rent = monthly_rent
    service_charge = float(u.get("service_charge") or 0)
    lease_id = f"lease-{uuid.uuid4().hex[:8]}"
    lease = {
        "id": lease_id, "tenant_id": tenant_id, "unit_id": unit_id, "property_id": u["property_id"],
        "start_date": start_date_value.isoformat(), "end_date": end_date,
        "rent": rent_per_period, "deposit": deposit_due,
        "service_charge": service_charge,
        "first_month_rent_due": first_month_rent_due,
        "initial_total_due": initial_total_due,
        "policy_snapshot": deepcopy(policy_configuration),
        "payment_frequency": payment_frequency,
        "payment_due_day": schedule_policy.get("due_day", 5),
        "grace_period_days": schedule_policy.get("grace_period_days", 5),
        "notice_period_days": lease_terms.get("termination_notice_days", 30),
        "occupant_count": occupant_count,
        "status": "active",
    }
    if requires_upfront:
        collected = float(initial_payment["amount"])
        method = initial_payment["method"]
        reference = (initial_payment.get("reference") or "").strip() or None
        move_in_rent_and_service = round(first_month_rent_due + service_charge, 2)
        rent_collected = min(collected, move_in_rent_and_service)
        deposit_collected = min(max(collected - rent_collected, 0), deposit_due)
        for payment_type, paid_amount, payment_period in (
            ("move_in_rent", rent_collected, billing_period_for_date(start_date_value, payment_frequency)),
            ("deposit", deposit_collected, f"deposit:{lease_id}"),
        ):
            if paid_amount <= 0:
                continue
            PAYMENTS.append({
                "id": f"pay-{uuid.uuid4().hex[:8]}", "lease_id": lease_id,
                "unit_id": u["id"], "property_id": u["property_id"], "tenant_id": tenant_id,
                "date": (initial_payment.get("date") or TODAY.isoformat()), "amount": paid_amount,
                "applied_amount": paid_amount, "credit_issued": 0, "credit_used": 0,
                "credit_refunded": 0, "type": payment_type, "period": payment_period,
                "method": method, "reference": reference, "surplus_action": "carry",
            })
        excess = round(collected - move_in_rent_and_service - deposit_due, 2)
        if excess > 0:
            PAYMENTS.append({
                "id": f"pay-{uuid.uuid4().hex[:8]}", "lease_id": lease_id,
                "unit_id": u["id"], "property_id": u["property_id"], "tenant_id": tenant_id,
                "date": (initial_payment.get("date") or TODAY.isoformat()), "amount": excess,
                "applied_amount": 0, "credit_issued": excess, "credit_used": 0,
                "credit_refunded": 0, "type": "credit",
                "period": billing_period_for_date(start_date_value, payment_frequency),
                "method": method, "reference": reference, "surplus_action": "carry",
            })
    LEASES.append(lease)
    u["status"] = "occupied"
    try:
        tenant_user_id = tenant.get("user_id")
        tenant_mobile_user_id = tenant.get("mobile_user_id")
        if tenant_user_id or tenant_mobile_user_id:
            connection = None
            try:
                existing_connection_id = int(tenant.get("connection_id"))
            except (TypeError, ValueError):
                existing_connection_id = None
            if existing_connection_id is not None:
                candidate = db.session.get(BusinessConnection, existing_connection_id)
                if candidate is not None and (
                    candidate.organization_id == g.property_management_user.organization_id
                    and candidate.module_id == g.property_management_module.id
                    and candidate.user_id == tenant_user_id
                    and candidate.mobile_user_id == tenant_mobile_user_id
                ):
                    connection = candidate
            if connection is None:
                connection = BusinessConnection.query.filter_by(
                    organization_id=g.property_management_user.organization_id,
                    user_id=tenant_user_id,
                    mobile_user_id=tenant_mobile_user_id,
                    module_id=g.property_management_module.id,
                ).first()
            if connection is None:
                connection = BusinessConnection(
                    organization_id=g.property_management_user.organization_id,
                    user_id=tenant_user_id,
                    mobile_user_id=tenant_mobile_user_id,
                    module_id=g.property_management_module.id,
                    relationship_type="tenant",
                    status=ConnectionStatus.ACTIVE,
                )
                db.session.add(connection)
                db.session.flush()
            else:
                connection.status = ConnectionStatus.ACTIVE
                connection.relationship_type = "tenant"
            tenant["connection_id"] = connection.id

        persist_property_store()
        lease_row = g.property_management_rows["leases"].get(lease_id)
        if lease_row is None:
            raise ValueError("The new lease could not be persisted.")
        if availability_request is not None:
            tenant_row = g.property_management_rows["tenants"].get(tenant_id)
            if tenant_row is None:
                raise ValueError("The requesting customer could not be persisted.")
            availability_request.status = "assigned"
            availability_request.assigned_tenant_id = tenant_row.id
            availability_request.assigned_lease_id = lease_row.id
            availability_request.assigned_at = datetime.utcnow()
            availability_request.decision_message = (
                f"You have been assigned to unit {u['unit_number']}."
            )
            if availability_request.requester_user_id or availability_request.requester_mobile_user_id:
                notification_model = (
                    MobileUserNotification
                    if availability_request.requester_mobile_user_id
                    else MobileCustomerNotification
                )
                db.session.add(notification_model(
                    **(
                        {"mobile_user_id": availability_request.requester_mobile_user_id}
                        if availability_request.requester_mobile_user_id
                        else {"user_id": availability_request.requester_user_id}
                    ),
                    title="Rental assignment complete",
                    body=availability_request.decision_message,
                    notification_type="rentalAvailability",
                    details={
                        "request_id": availability_request.public_id,
                        "status": "assigned",
                        "property_name": availability_request.property.name,
                        "unit_number": u["unit_number"],
                    },
                ))
        db.session.add(PropertyLeasePolicySnapshot(
            lease_id=lease_row.id,
            first_month_rent_due=first_month_rent_due,
            deposit_due=deposit_due,
            initial_total_due=lease["initial_total_due"],
            configuration_snapshot=deepcopy(policy_configuration),
        ))
        db.session.commit()
    except (SQLAlchemyError, ValueError):
        db.session.rollback()
        current_app.logger.exception("Unable to persist the tenant lease and occupancy update.")
        return error("The tenant and lease could not be saved. No unit assignment was made.", 500)
    return success(lease, "Lease created and tenant assigned.")


@real_estate_bp.route("/api/leases/<lease_id>/terminate", methods=["POST"])
def api_terminate_lease(lease_id):
    lease = next((l for l in LEASES if l["id"] == lease_id), None)
    if not lease or lease["status"] not in ("active", "expiring_soon"):
        return error("Only an active lease can be terminated.")
    tenant = get_tenant(lease["tenant_id"])
    archive_tenant = bool(tenant) and not any(
        other["tenant_id"] == tenant["id"] and other["id"] != lease_id and
        other["status"] in ("active", "expiring_soon")
        for other in LEASES
    )
    if archive_tenant:
        try:
            update_persisted_tenant_status(tenant, "archived")
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Unable to archive the property tenant account.")
            return error("The tenant account could not be archived. The lease was not terminated.", 500)
    lease["status"] = "terminated"
    lease["terminated_at"] = datetime.utcnow().isoformat()
    unit = get_unit(lease["unit_id"])
    if unit:
        unit["status"] = "vacant"
    if archive_tenant:
        tenant["status"] = "archived"
        tenant["archived_at"] = datetime.utcnow().isoformat()
    if tenant:
        has_other_current_lease = any(
            other["tenant_id"] == tenant["id"]
            and other["id"] != lease_id
            and _store_lease_is_current(other)
            for other in LEASES
        )
        if not has_other_current_lease and tenant.get("connection_id"):
            try:
                connection = db.session.get(
                    BusinessConnection, int(tenant["connection_id"])
                )
            except (TypeError, ValueError):
                connection = None
            if (
                connection is not None
                and connection.organization_id == g.property_management_user.organization_id
                and connection.module_id == g.property_management_module.id
                and connection.relationship_type == "tenant"
            ):
                connection.status = ConnectionStatus.REVOKED
                connection.updated_at = datetime.utcnow()
    hook_errors = emit_lifecycle_event("lease.terminated", {
        "lease": dict(lease),
        "tenant": dict(tenant) if tenant else None,
        "unit": dict(unit) if unit else None,
    })
    return success({"lease": lease, "tenant": tenant, "hook_errors": hook_errors}, "Lease terminated. Tenant archived if no other active lease remains.")


def _store_lease_is_current(lease, today=None):
    if (lease.get("status") or "").casefold() not in ("active", "expiring_soon"):
        return False
    today = today or date.today()
    try:
        start_date = date.fromisoformat(str(lease.get("start_date"))[:10])
        end_value = lease.get("end_date")
        end_date = date.fromisoformat(str(end_value)[:10]) if end_value else None
    except (TypeError, ValueError):
        return False
    return start_date <= today and (end_date is None or end_date >= today)


@real_estate_bp.route("/api/leases/<lease_id>/renew", methods=["POST"])
def api_renew_lease(lease_id):
    lease = next((item for item in LEASES if item["id"] == lease_id), None)
    if not lease or lease["status"] not in ("active", "expiring_soon"):
        return error("Only an active lease can be renewed.")
    unit_for_policy = get_unit(lease["unit_id"])
    property_row = (
        g.property_management_rows["properties"].get(unit_for_policy["property_id"])
        if unit_for_policy else None
    )
    property_policy = PropertyPolicy.query.filter_by(property_id=property_row.id).first() if property_row else None
    renewal_configuration = (
        property_policy.configuration if property_policy and isinstance(property_policy.configuration, dict)
        else deepcopy(DEFAULT_PROPERTY_POLICIES)
    )
    lease_terms = renewal_configuration.get("lease_terms", {})
    if not lease_terms.get("renewal_allowed", True):
        return error("This property's policy does not allow lease renewal.", 409)
    payload = request.get_json(silent=True) or {}
    try:
        start_date = date.fromisoformat(payload.get("start_date", ""))
        end_date = date.fromisoformat(payload["end_date"]) if payload.get("end_date") else None
        rent = float(payload.get("rent", lease["rent"]))
    except (TypeError, ValueError):
        return error("Provide valid renewal dates and rent.")
    if end_date and end_date <= start_date:
        return error("The renewal end date must be after its start date.")
    if lease.get("end_date") and start_date <= date.fromisoformat(lease["end_date"]):
        return error("The renewal must start after the current lease ends.")
    if not math.isfinite(rent) or rent < 0:
        return error("Renewal rent must be a finite non-negative amount.")
    unit = get_unit(lease["unit_id"])
    if not unit:
        return error("The lease unit could not be found.", 404)
    if any(
        item["unit_id"] == unit["id"] and item["id"] != lease_id and
        item["status"] in ("active", "expiring_soon")
        for item in LEASES
    ):
        return error("This unit already has another active lease.")

    schedule = renewal_configuration.get("rent_schedule", {})
    configured_frequency = schedule.get("frequency", lease.get("payment_frequency", "Monthly"))
    if (payload.get("payment_frequency") or configured_frequency) != configured_frequency:
        return error("The rent frequency is set by this property's current policy.", 409)
    adjustment = renewal_configuration.get("rent_adjustment", {})
    prior_rent_monthly = float(lease["rent"]) / _period_multiplier(lease.get("payment_frequency", "Monthly"))
    renewed_rent_monthly = rent / _period_multiplier(configured_frequency)
    if renewed_rent_monthly > prior_rent_monthly and not adjustment.get("enabled"):
        return error("This property's policy does not allow a rent increase at renewal.", 409)
    if adjustment.get("enabled") and renewed_rent_monthly > prior_rent_monthly:
        try:
            notice_date = date.fromisoformat(payload.get("adjustment_notice_date", ""))
        except (TypeError, ValueError):
            return error("Enter the date the tenant received the rent adjustment notice.", 422)
        notice_days = int(adjustment.get("notice_period_days", 90))
        if notice_date > start_date - timedelta(days=notice_days):
            return error(f"Provide at least {notice_days} days' notice before the increased rent starts.", 409)
        old_start = date.fromisoformat(str(lease.get("start_date"))[:10])
        min_interval = int(adjustment.get("minimum_interval_months", 12))
        earliest_month_index = old_start.month - 1 + min_interval
        earliest_year = old_start.year + earliest_month_index // 12
        earliest_month = earliest_month_index % 12 + 1
        earliest_date = date(
            earliest_year, earliest_month,
            min(old_start.day, monthrange(earliest_year, earliest_month)[1]),
        )
        if start_date < earliest_date:
            return error(f"A rent increase is allowed only after {min_interval} months.", 409)
        maximum = float(adjustment.get("maximum_adjustment", 0) or 0)
        increase = renewed_rent_monthly - prior_rent_monthly
        allowed_increase = (
            prior_rent_monthly * maximum / 100
            if adjustment.get("adjustment_mode") == "percentage" else maximum
        )
        if increase > allowed_increase + 0.01:
            return error("The proposed rent increase exceeds the property's configured limit.", 409)

    configured_duration = lease_terms.get("duration_months")
    if configured_duration:
        policy_end_date = _lease_end_date_for_duration(start_date, configured_duration)
        if end_date and end_date != policy_end_date:
            return error("The renewal end date must match this property's configured lease duration.", 409)
        end_date = policy_end_date

    renewed = dict(lease)
    renewed.update({
        "id": f"lease-{uuid.uuid4().hex[:8]}",
        "renewed_from_id": lease_id,
        "start_date": start_date.isoformat(),
        "end_date": end_date.isoformat() if end_date else None,
        "rent": rent,
        "payment_frequency": configured_frequency,
        "payment_due_day": schedule.get("due_day", lease.get("payment_due_day", 5)),
        "grace_period_days": schedule.get("grace_period_days", lease.get("grace_period_days", 5)),
        "notice_period_days": lease_terms.get("termination_notice_days", lease.get("notice_period_days", 30)),
        "policy_snapshot": deepcopy(renewal_configuration),
        "status": "active",
    })
    if renewed["payment_frequency"] not in PAYMENT_FREQUENCIES:
        return error("Choose a valid payment frequency.")
    tenant = get_tenant(renewed["tenant_id"])
    try:
        update_persisted_tenant_status(tenant, "active")
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to restore the renewed property tenant account.")
        return error("The tenant account could not be restored. The lease was not renewed.", 500)

    carried_credit = max(lease_credit_balance(lease_id), 0)
    if carried_credit:
        for payment in PAYMENTS:
            if payment["lease_id"] == lease_id:
                available = (
                    float(payment.get("credit_issued", 0)) -
                    float(payment.get("credit_used", 0)) -
                    float(payment.get("credit_refunded", 0))
                )
                payment["credit_used"] = float(payment.get("credit_used", 0)) + max(available, 0)
        PAYMENTS.append({
            "id": f"pay-{uuid.uuid4().hex[:8]}", "lease_id": renewed["id"],
            "unit_id": renewed["unit_id"], "property_id": renewed["property_id"],
            "tenant_id": renewed["tenant_id"], "date": TODAY.isoformat(), "amount": 0,
            "applied_amount": 0, "credit_issued": carried_credit, "credit_used": 0,
            "credit_refunded": 0, "type": "credit", "period": billing_period_for_date(
                start_date, renewed["payment_frequency"]
            ), "method": "Credit carried forward", "reference": None,
        })

    lease["status"] = "renewed"
    LEASES.append(renewed)
    unit["status"] = "occupied"
    if tenant:
        tenant["status"] = "active"
        tenant.pop("archived_at", None)
        tenant["unit_reference"] = f"{unit['property_id']} / {unit['unit_number']}"
        renewed["tenant_details"] = {
            "id": tenant["id"], "name": tenant["name"], "status": tenant["status"],
            "unit_reference": tenant["unit_reference"],
        }
    hook_errors = emit_lifecycle_event("lease.renewed", {
        "previous_lease": dict(lease),
        "lease": dict(renewed),
        "tenant": dict(tenant) if tenant else None,
    })
    try:
        persist_property_store()
        renewed_row = g.property_management_rows["leases"].get(renewed["id"])
        if renewed_row is None:
            raise ValueError("The renewed lease could not be persisted.")
        db.session.add(PropertyLeasePolicySnapshot(
            lease_id=renewed_row.id,
            deposit_due=renewed.get("deposit", 0),
            initial_total_due=0,
            configuration_snapshot=deepcopy(renewal_configuration),
        ))
        db.session.commit()
    except (SQLAlchemyError, ValueError):
        db.session.rollback()
        current_app.logger.exception("Unable to persist the renewed lease policy snapshot.")
        return error("The lease renewal could not be saved. Please try again.", 500)
    return success({"lease": renewed, "tenant": tenant, "hook_errors": hook_errors}, "Lease renewed with updated terms.")


@real_estate_bp.route("/api/leases/<lease_id>/payments", methods=["POST"])
def api_record_lease_payment(lease_id):
    lease = next((item for item in LEASES if item["id"] == lease_id), None)
    if not lease or lease["status"] not in ("active", "expiring_soon"):
        return error("Payments can only be recorded for an active lease.")
    payload = request.get_json(silent=True) or {}
    try:
        amount = float(payload.get("amount"))
    except (TypeError, ValueError):
        return error("Enter a numeric payment amount.")
    if not math.isfinite(amount) or amount <= 0:
        return error("Payment amount must be a finite amount greater than zero.")
    method = payload.get("method")
    if method not in PAYMENT_METHODS:
        return error("Choose a valid payment method.")
    period = (payload.get("period") or "").strip()
    if not period:
        return error("Choose the rent period this payment covers.")
    payment_type = payload.get("payment_type", "rent")
    if payment_type not in {"rent", "deposit"}:
        return error("Choose whether this payment is for rent or the security deposit.")
    try:
        payment_date = date.fromisoformat(payload.get("date") or TODAY.isoformat())
    except (TypeError, ValueError):
        return error("Enter a valid payment date.")
    configuration = _policy_config_for_lease(lease)
    payment_rules = configuration.get("payment_rules", {})
    surplus_action = payment_rules.get("overpayment_action", "carry")
    waive_late_fee = payload.get("waive_late_fee") is True

    if payment_type == "deposit":
        summary = lease_deposit_summary(lease)
        if summary["amount_due"] <= 0:
            return error("This lease does not require a security deposit.", 409)
        due_remaining = summary["remaining_due"]
        applied = min(amount, due_remaining)
        surplus = round(amount - applied, 2)
        if not payment_rules.get("partial_payments", True) and applied < due_remaining:
            return error("This property's policy does not allow partial deposit payments.", 409)
        if surplus > 0 and not payment_rules.get("allow_overpayments", True):
            return error("This property's policy does not allow overpayments.", 409)
        payment = {
            "id": f"pay-{uuid.uuid4().hex[:8]}", "lease_id": lease_id,
            "unit_id": lease["unit_id"], "property_id": lease["property_id"],
            "tenant_id": lease["tenant_id"], "date": payment_date.isoformat(),
            "amount": amount, "applied_amount": round(applied, 2), "type": "deposit",
            "period": summary["period"], "method": method,
            "reference": (payload.get("reference") or "").strip() or None,
            "credit_issued": surplus if surplus_action == "carry" else 0,
            "credit_used": 0, "credit_refunded": surplus if surplus_action == "refund" else 0,
            "surplus_action": surplus_action, "late_fee_amount": 0,
            "late_fee_waived": False,
        }
        PAYMENTS.append(payment)
        payment["summary"] = lease_deposit_summary(lease)
        return success(payment, "Security deposit payment recorded.")

    try:
        _period_due_date(lease, period)
    except (TypeError, ValueError, OverflowError):
        return error("Choose a valid rent period.")

    summary = lease_payment_summary(
        lease, period, as_of=payment_date, waive_late_fee=waive_late_fee
    )
    late_fee_already_assessed = _late_fee_already_assessed(lease_id, period)
    due_remaining = max(summary["amount_due"] - summary["paid_for_period"], 0)
    credit_used = min(summary["credit_balance"], due_remaining)
    cash_applied = min(amount, max(due_remaining - credit_used, 0))
    surplus = round(amount - cash_applied, 2)
    if not payment_rules.get("partial_payments", True) and cash_applied + credit_used < due_remaining:
        return error("This property's policy does not allow partial rent payments.", 409)
    if surplus > 0 and not payment_rules.get("allow_overpayments", True):
        return error("This property's policy does not allow overpayments.", 409)

    remaining_credit_to_use = credit_used
    for previous in PAYMENTS:
        if previous["lease_id"] != lease_id:
            continue
        available = (
            float(previous.get("credit_issued", 0)) -
            float(previous.get("credit_used", 0)) -
            float(previous.get("credit_refunded", 0))
        )
        used_now = min(max(available, 0), remaining_credit_to_use)
        if used_now:
            previous["credit_used"] = float(previous.get("credit_used", 0)) + used_now
            remaining_credit_to_use -= used_now
        if remaining_credit_to_use <= 0:
            break

    payment = {
        "id": f"pay-{uuid.uuid4().hex[:8]}", "lease_id": lease_id,
        "unit_id": lease["unit_id"], "property_id": lease["property_id"],
        "tenant_id": lease["tenant_id"], "date": payload.get("date") or TODAY.isoformat(),
        "amount": amount, "applied_amount": round(cash_applied + credit_used, 2),
        "type": payment_type, "period": period, "method": method,
        "reference": (payload.get("reference") or "").strip() or None,
        "credit_issued": surplus if surplus_action == "carry" else 0,
        "credit_used": 0, "credit_refunded": surplus if surplus_action == "refund" else 0,
        "surplus_action": surplus_action,
        "late_fee_amount": 0 if waive_late_fee or late_fee_already_assessed else round(float(summary.get("late_fee_due") or 0), 2),
        "late_fee_waived": bool(waive_late_fee and summary.get("late_fee_due")),
    }
    PAYMENTS.append(payment)
    payment["summary"] = lease_payment_summary(lease, period)
    return success(payment, "Payment recorded.")


@real_estate_bp.route("/api/leases/<lease_id>/payments", methods=["GET"])
def api_lease_payment_summary(lease_id):
    lease = next((item for item in LEASES if item["id"] == lease_id), None)
    if not lease:
        return error("Lease not found.", 404)
    period = (request.args.get("period") or "").strip()
    if request.args.get("type") == "deposit":
        return success(lease_deposit_summary(lease))
    if not period:
        return error("Choose a rent period.")
    as_of = request.args.get("as_of") or TODAY.isoformat()
    try:
        date.fromisoformat(as_of)
        _period_due_date(lease, period)
    except (TypeError, ValueError, OverflowError):
        return error("Choose a valid rent period and date.")
    return success(lease_payment_summary(lease, period, as_of=as_of))


# ---------------------------------------------------------------------------
# PROPERTY-SCOPED LISTS: tenants / leases / maintenance / expenses / utilities
# ---------------------------------------------------------------------------

@real_estate_bp.route("/api/properties/<property_id>/tenants", methods=["GET"])
def api_property_tenants(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    unit_ids = {u["id"] for u in units_for_property(property_id)}
    tenant_ids = {l["tenant_id"] for l in LEASES if l["unit_id"] in unit_ids and l["status"] in ("active", "expiring_soon")}
    out = []
    for t in TENANTS:
        if t["id"] in tenant_ids:
            lease = next((l for l in LEASES if l["tenant_id"] == t["id"] and l["unit_id"] in unit_ids and l["status"] in ("active", "expiring_soon")), None)
            row = dict(t)
            if lease:
                unit = get_unit(lease["unit_id"])
                tenant_row = g.property_management_rows["tenants"].get(t["id"])
                row["unit_number"] = unit["unit_number"] if unit else None
                row["unit_reference"] = t.get("unit_reference") or (unit["unit_number"] if unit else None)
                row["lease_id"] = lease["id"]
                row["system_tenant_id"] = tenant_row.id if tenant_row else t.get("system_tenant_id")
                row["current_lease"] = {
                    "status": lease["status"],
                    "start_date": lease["start_date"],
                    "end_date": lease.get("end_date"),
                    "rent": lease["rent"],
                    "payment_frequency": lease.get("payment_frequency", "Monthly"),
                }
                row["invitation_code"] = t.get("invitation_code")
                row["user_linked"] = bool(t.get("user_id") or t.get("mobile_user_id"))
                row["mobile_linked"] = bool(t.get("mobile_user_id"))
            out.append(row)
    return success(out)


@real_estate_bp.route("/api/properties/<property_id>/leases", methods=["GET"])
def api_property_leases(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    status = request.args.get("status")
    leases = [l for l in LEASES if l["property_id"] == property_id]
    if status == "active":
        leases = [l for l in leases if l["status"] in ("active", "expiring_soon")]
    elif status == "archived":
        leases = [l for l in leases if l["status"] not in ("active", "expiring_soon")]
    elif status and status != "all":
        leases = [l for l in leases if l["status"] == status]
    out = []
    for l in leases:
        row = dict(l)
        unit = get_unit(l["unit_id"])
        tenant = get_tenant(l["tenant_id"])
        row["unit_number"] = unit["unit_number"] if unit else None
        row["tenant_name"] = tenant["name"] if tenant else None
        row["payment_summary"] = lease_payment_summary(l)
        row["payments"] = payments_for_lease(l["id"])
        out.append(row)
    return success(out)


@real_estate_bp.route("/api/properties/<property_id>/maintenance", methods=["GET"])
def api_property_maintenance(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    status = request.args.get("status")
    records = [m for m in MAINTENANCE if m["property_id"] == property_id]
    if status and status != "all":
        records = [m for m in records if m["status"] == status]
    out = []
    for m in records:
        row = dict(m)
        unit = get_unit(m["unit_id"])
        row["unit_number"] = unit["unit_number"] if unit else None
        out.append(row)
    return success(sorted(out, key=lambda r: r["reported_date"], reverse=True))


@real_estate_bp.route("/api/properties/<property_id>/maintenance", methods=["POST"])
def api_create_maintenance(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    payload = request.get_json(silent=True) or {}
    unit_id = payload.get("unit_id")
    issue = (payload.get("issue") or "").strip()
    if not unit_id or not issue:
        return error("unit_id and issue are required.")
    unit = get_unit(unit_id)
    if not unit or unit["property_id"] != property_id:
        return error("Unit does not belong to this property.")

    priority = payload.get("priority", "Medium")
    if priority not in MAINTENANCE_PRIORITIES:
        return error("Unknown priority.")

    lease = get_active_lease_for_unit(unit_id)
    record = {
        "id": f"maint-{uuid.uuid4().hex[:8]}", "property_id": property_id, "building_id": unit["building_id"],
        "unit_id": unit_id, "tenant_id": lease["tenant_id"] if lease else None,
        "issue": issue, "priority": priority, "status": "reported",
        "assigned_to": payload.get("assigned_to"), "cost": None,
        "reported_date": TODAY.isoformat(), "notes": payload.get("notes"),
    }
    MAINTENANCE.append(record)
    return success(record, "Maintenance request logged.")


@real_estate_bp.route("/api/maintenance/<maintenance_id>", methods=["PUT"])
def api_update_maintenance(maintenance_id):
    record = next((m for m in MAINTENANCE if m["id"] == maintenance_id), None)
    if not record:
        return error("Maintenance record not found.", 404)
    payload = request.get_json(silent=True) or {}
    if "status" in payload and payload["status"] not in MAINTENANCE_STATUSES:
        return error("Unknown status.")
    for field in ["status", "priority", "assigned_to", "cost", "notes"]:
        if field in payload:
            record[field] = payload[field]
    return success(record, "Maintenance record updated.")


@real_estate_bp.route("/api/properties/<property_id>/expenses", methods=["GET"])
def api_property_expenses(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    period_start, period_end = period_window(None, "Monthly", TODAY)
    results = []
    for expense in EXPENSES:
        if expense["property_id"] != property_id:
            continue
        affected_leases = _expense_active_lease_count(expense, period_start, period_end)
        if expense.get("recurring"):
            per_lease = expense_monthly_amount_per_lease(expense, max(affected_leases, 1))
            actual_cost = recurring_monthly_amount(expense)
        else:
            per_lease = expense_amount_per_lease(expense, max(affected_leases, 1))
            actual_cost = float(expense.get("amount") or 0)
        projected_recovery = round(per_lease * affected_leases, 2)
        results.append({
            **expense,
            "active_lease_count": affected_leases,
            "projected_recovery": projected_recovery,
            "projected_income": round(max(projected_recovery - actual_cost, 0), 2),
        })
    return success(sorted(results, key=lambda e: e["date"], reverse=True))


@real_estate_bp.route("/api/properties/<property_id>/expenses", methods=["POST"])
def api_create_expense(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    payload = request.get_json(silent=True) or {}
    category = payload.get("category")
    try:
        amount = float(payload.get("amount"))
    except (TypeError, ValueError):
        return error("A numeric amount is required.")
    if not math.isfinite(amount) or amount < 0:
        return error("Amount must be a finite non-negative number.")
    allocation_basis = payload.get("allocation_basis", "split")
    if allocation_basis not in {"split", "per_lease"}:
        return error("Choose whether to split the expense or charge an amount per lease.")
    lease_charge_amount = None
    if allocation_basis == "per_lease":
        try:
            lease_charge_amount = float(payload.get("lease_charge_amount", amount))
        except (TypeError, ValueError):
            return error("Enter a valid amount to charge to each lease.")
        if not math.isfinite(lease_charge_amount) or lease_charge_amount < 0:
            return error("The amount charged to each lease must be finite and non-negative.")
    if category not in EXPENSE_CATEGORIES:
        return error("Unknown expense category.")
    frequency = payload.get("frequency") or ("Monthly" if payload.get("recurring") else "One-time")
    if frequency not in EXPENSE_FREQUENCIES:
        return error("Unknown expense frequency.")

    unit_id = payload.get("unit_id")
    if unit_id:
        unit = get_unit(unit_id)
        if not unit or unit["property_id"] != property_id:
            return error("Unit does not belong to this property.")

    record = {
        "id": f"exp-{uuid.uuid4().hex[:8]}", "property_id": property_id,
        "building_id": payload.get("building_id"), "unit_id": unit_id,
        "category": category, "amount": amount, "date": payload.get("date") or TODAY.isoformat(),
        "supplier": payload.get("supplier"), "payment_method": payload.get("payment_method"),
        "recurring": frequency != "One-time", "frequency": frequency, "notes": payload.get("notes"),
        "allocation_mode": "none", "unit_ids": [],
        "allocation_basis": allocation_basis,
        "lease_charge_amount": lease_charge_amount,
    }
    EXPENSES.append(record)
    return success(record, "Expense recorded.")


@real_estate_bp.route("/api/properties/<property_id>/expenses/<expense_id>", methods=["PUT"])
def api_update_expense(property_id, expense_id):
    expense = next((
        item for item in EXPENSES
        if item["id"] == expense_id and item["property_id"] == property_id
    ), None)
    if not expense:
        return error("Expense not found.", 404)
    payload = request.get_json(silent=True) or {}

    if "category" in payload:
        if payload["category"] not in EXPENSE_CATEGORIES:
            return error("Unknown expense category.")
        expense["category"] = payload["category"]
    if "amount" in payload:
        try:
            amount = float(payload["amount"])
        except (TypeError, ValueError):
            return error("A numeric amount is required.")
        if not math.isfinite(amount) or amount < 0:
            return error("Amount must be a finite non-negative number.")
        expense["amount"] = amount
    if "allocation_basis" in payload or "lease_charge_amount" in payload:
        allocation_basis = payload.get("allocation_basis", expense.get("allocation_basis", "per_lease"))
        if allocation_basis not in {"split", "per_lease"}:
            return error("Choose whether to split the expense or charge an amount per lease.")
        expense["allocation_basis"] = allocation_basis
        if allocation_basis == "split":
            expense["lease_charge_amount"] = None
        elif "lease_charge_amount" in payload:
            try:
                lease_charge_amount = float(payload.get("lease_charge_amount"))
            except (TypeError, ValueError):
                return error("Enter a valid amount to charge to each lease.")
            if not math.isfinite(lease_charge_amount) or lease_charge_amount < 0:
                return error("The amount charged to each lease must be finite and non-negative.")
            expense["lease_charge_amount"] = lease_charge_amount
    if "frequency" in payload:
        if payload["frequency"] not in EXPENSE_FREQUENCIES:
            return error("Unknown expense frequency.")
        expense["frequency"] = payload["frequency"]
        expense["recurring"] = payload["frequency"] != "One-time"
    for field in ("supplier", "date", "payment_method", "notes"):
        if field in payload:
            expense[field] = payload[field]
    if "allocation_mode" in payload or "unit_ids" in payload:
        allocation_mode = payload.get("allocation_mode", expense.get("allocation_mode", "none"))
        if allocation_mode not in ("none", "all", "include", "exclude"):
            return error("Choose all units, selected units, excluded units, or no units.")
        unit_ids = payload.get("unit_ids", expense.get("unit_ids", []))
        if not isinstance(unit_ids, list) or any(not isinstance(unit_id, str) for unit_id in unit_ids):
            return error("Unit selections must be a list of unit IDs.")
        valid_unit_ids = {unit["id"] for unit in units_for_property(property_id)}
        if not set(unit_ids).issubset(valid_unit_ids):
            return error("One or more selected units do not belong to this property.")
        expense["allocation_mode"] = allocation_mode
        expense["unit_ids"] = list(dict.fromkeys(unit_ids))
    return success(expense, "Expense updated.")


@real_estate_bp.route("/api/properties/<property_id>/utilities", methods=["GET"])
def api_property_utilities(property_id):
    if not get_property(property_id):
        return error("Property not found.", 404)
    return success([u for u in UTILITIES if u["property_id"] == property_id])


# ---------------------------------------------------------------------------
# MOBILE / GPS-READY NEARBY RENTALS
# (spec sections 8, 18, 26, 48 — clean JSON, not tied to the web template)
# ---------------------------------------------------------------------------

def _haversine_km(lat1, lon1, lat2, lon2):
    R = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dlambda / 2) ** 2
    return 2 * R * math.asin(math.sqrt(a))


@real_estate_bp.route("/api/nearby-rentals", methods=["GET"])
def api_nearby_rentals():
    try:
        lat = float(request.args.get("latitude"))
        lng = float(request.args.get("longitude"))
    except (TypeError, ValueError):
        return error("latitude and longitude query parameters are required.")
    radius_km = float(request.args.get("radius", 10))

    results = []
    for p in PROPERTIES:
        if p["status"] != "active" or p.get("latitude") is None:
            continue
        distance = round(_haversine_km(lat, lng, p["latitude"], p["longitude"]), 2)
        if distance > radius_km:
            continue
        available_units = [u for u in units_for_property(p["id"]) if u["status"] in ("vacant", "available")]
        for u in available_units:
            results.append({
                "property_id": p["id"], "property_name": p["name"],
                "latitude": p["latitude"], "longitude": p["longitude"], "distance_km": distance,
                "unit_id": u["id"], "unit_type": u["unit_type"], "unit_number": u["unit_number"],
                "rent": u["rent"], "deposit": u["deposit"], "availability": u["status"],
                "images": u["images"] or [p.get("viewing_image") or p.get("image")],
                "property_image": p.get("viewing_image") or p.get("image"),
            })

    results.sort(key=lambda r: r["distance_km"])
    return success(results)


# ---------------------------------------------------------------------------
# BLUEPRINT REGISTRATION
#
#   from .routes.real_estate import real_estate_bp
#   app.register_blueprint(real_estate_bp)
#
# Adjust the import path to match wherever this file lives in the UOMS
# Flask package (e.g. app/routes/real_estate.py, as named in the spec).
# ---------------------------------------------------------------------------
