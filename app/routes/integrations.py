"""Central provider boundary for OTP, WhatsApp, Daraja callbacks and chat."""

####################################
import os
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
####################################

import base64
import hashlib
import hmac
import ipaddress
import logging
import threading
import time
from collections import defaultdict, deque

from flask import Blueprint, current_app, g, jsonify, request, session

from .. import db
from ..models.core.modules import Module
from ..models.core.users import AccountStatus, User
from ..models.modules.property.leases import PropertyLease
from ..models.modules.property.properties import Property
from ..models.modules.property.tenants import Tenant
from ..security.workspace_permissions import has_workspace_permission
from ..services.integration_providers import (
    ProviderNotConfigured,
    ProviderRequestFailed,
    generate_openai_reply,
    send_mobile_otp as _send_mobile_otp,
    send_registration_otp as _send_registration_otp,
    send_whatsapp_message,
)

log = logging.getLogger(__name__)
integrations_bp = Blueprint("integrations", __name__, url_prefix="/api/v1")
_chat_rates = defaultdict(deque)
_chat_rate_lock = threading.Lock()
_STOP_WORDS = {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT"}


def send_registration_otp(email, code, ttl_minutes=10):
    #print(f"Dennis: {code} (expires in {ttl_minutes} minutes)")
    smtp_user = os.environ.get("SMTP_USER")  # e.g. info@midversile.com
    smtp_host = "smtp.gmail.com"
    smtp_pass = os.environ.get("SMTP_PASS").replace(" ", "") # Use a secure method to store and retrieve this
    #return True, print(f"SMTP_USER: {smtp_user}, SMTP_PASS: {smtp_pass}")  # Debugging line

    msg = EmailMessage()
    msg["From"] = f"Midversile <{smtp_user}>"
    msg["To"] = email
    msg["Subject"] = "Your Midversile verification code"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="midversile.com")
    msg["Reply-To"] = smtp_user
    msg.set_content(
        f"Your verification code is {code}.\n"
        f"It expires in {ttl_minutes} minutes. "
        "If you did not request this, you can ignore this email."
    )

    try:
        with smtplib.SMTP(smtp_host, 587, timeout=15) as server:
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.send_message(msg)
        print("done sending email")
        return True
    except (smtplib.SMTPException, OSError):
        return False  # don't log the code or the password
    #return _send_registration_otp(email, code)


def send_mobile_otp(phone, code):
    return _send_mobile_otp(phone, code)


def _allowed_callback_ip():
    allowed = [
        value.strip()
        for value in current_app.config.get("DARAJA_CALLBACK_ALLOWED_IPS", "").split(",")
        if value.strip()
    ]
    if not allowed:
        return True
    try:
        remote = ipaddress.ip_address(request.remote_addr or "")
        return any(remote in ipaddress.ip_network(value, strict=False) for value in allowed)
    except ValueError:
        return False


def _is_twilio_request():
    auth_token = current_app.config.get("TWILIO_AUTH_TOKEN", "")
    base_url = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
    signature = request.headers.get("X-Twilio-Signature", "")
    if not auth_token or not base_url or not signature:
        return False
    url = base_url + request.path
    if request.query_string:
        url += "?" + request.query_string.decode("ascii", errors="ignore")
    signed = url + "".join(
        key + value
        for key, value in sorted(
            (str(key), str(value)) for key, value in request.form.items()
        )
    )
    expected = base64.b64encode(
        hmac.new(auth_token.encode("utf-8"), signed.encode("utf-8"), hashlib.sha1).digest()
    ).decode("ascii")
    return hmac.compare_digest(signature, expected)


@integrations_bp.post("/integrations/daraja/stk/callback/<token>")
def daraja_stk_callback(token):
    expected = current_app.config.get("DARAJA_CALLBACK_TOKEN", "")
    if len(expected) < 32 or not hmac.compare_digest(token, expected) or not _allowed_callback_ip():
        return jsonify({"error": "forbidden"}), 403
    payload = request.get_json(silent=True)
    if isinstance(payload, dict):
        try:
            from ..services.stk_payments import handle_callback
            handle_callback(payload)
        except Exception:
            db.session.rollback()
            log.exception("Daraja callback processing failed.")
            # Do not acknowledge a callback that failed before persistence; the
            # provider can retry it and the attempt can still be reconciled.
            return jsonify({"ResultCode": 1, "ResultDesc": "Callback processing failed"}), 503
    # Malformed/unmatched callbacks are acknowledged to avoid retry storms;
    # payment attempts still require a matching callback plus STK Query.
    return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"}), 200


@integrations_bp.post("/integrations/twilio/sms-status")
def twilio_sms_status():
    if not _is_twilio_request():
        return jsonify({"error": "forbidden"}), 403
    sid = request.form.get("MessageSid", "")
    current_app.logger.info(
        "Twilio SMS status received sid_suffix=%s status=%s error=%s",
        sid[-6:], request.form.get("MessageStatus", ""), request.form.get("ErrorCode", ""),
    )
    return "", 204


@integrations_bp.post("/integrations/twilio/whatsapp")
def twilio_whatsapp_webhook():
    if not _is_twilio_request():
        return jsonify({"error": "forbidden"}), 403
    status = request.form.get("MessageStatus")
    if status:
        sid = request.form.get("MessageSid", "")
        current_app.logger.info(
            "Twilio WhatsApp status received sid_suffix=%s status=%s error=%s",
            sid[-6:], status, request.form.get("ErrorCode", ""),
        )
    # Acknowledge STOP/UNSUBSCRIBE messages. Persistent communication consent
    # is not represented by an existing model, so no new consent is implied.
    body = (request.form.get("Body") or "").strip().upper()
    if body in _STOP_WORDS:
        current_app.logger.info("WhatsApp opt-out keyword received; no outbound reply sent.")
    return "<Response></Response>", 200, {"Content-Type": "text/xml; charset=utf-8"}


def _resolve_property_and_tenant(payload):
    email = session.get("email")
    user = User.query.filter_by(email=email).first() if email else None
    if user is None or user.account_status != AccountStatus.ACTIVE or user.organization_id is None:
        return None, None, (jsonify({"error": "authentication_required"}), 401)
    property_ref = str(payload.get("property_id") or "").strip()
    tenant_ref = str(payload.get("tenant_id") or "").strip()
    if not property_ref or not tenant_ref:
        return None, None, (jsonify({"error": "property_and_tenant_required"}), 400)
    property_row = Property.query.filter_by(
        public_id=property_ref, organization_id=user.organization_id
    ).first()
    if property_row is None:
        try:
            property_row = Property.query.filter_by(
                id=int(property_ref.removeprefix("prop-")), organization_id=user.organization_id
            ).first()
        except ValueError:
            pass
    tenant_query = Tenant.query.filter_by(organization_id=user.organization_id)
    tenant = tenant_query.filter_by(public_id=tenant_ref).first()
    if tenant is None:
        try:
            tenant = tenant_query.filter_by(id=int(tenant_ref)).first()
        except ValueError:
            pass
    if property_row is None or tenant is None or tenant.archived_at is not None:
        return None, None, (jsonify({"error": "tenant_or_property_not_found"}), 404)
    module = Module.query.filter(Module.name.ilike("%property%")).first()
    can_send_invitation = bool(module) and any(
        has_workspace_permission(
            user,
            permission,
            module_id=module.id,
            resource_type="property",
            resource_id=property_row.id,
        )
        for permission in ("property.tenants.edit", "people.invite")
    )
    if not can_send_invitation:
        return None, None, (jsonify({"error": "forbidden"}), 403)
    lease = PropertyLease.query.filter(
        PropertyLease.property_id == property_row.id,
        PropertyLease.tenant_id == tenant.id,
        PropertyLease.status.in_(("active", "expiring_soon")),
    ).first()
    if lease is None:
        return None, None, (jsonify({"error": "tenant_not_linked_to_property"}), 404)
    return (user, property_row, tenant), lease, None


@integrations_bp.post("/integrations/whatsapp/tenant-message")
def send_tenant_whatsapp_message():
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"error": "invalid_request"}), 400
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "invalid_request"}), 400
    principal, lease, error = _resolve_property_and_tenant(payload)
    if error:
        return error
    _, property_row, tenant = principal
    body = payload.get("message")
    if not isinstance(body, str) or not body.strip() or len(body) > 1600:
        return jsonify({"error": "message_must_be_1_to_1600_characters"}), 422
    phone = str(tenant.phone or "").strip()
    if phone.startswith("+") and 8 <= len(phone[1:]) <= 15 and phone[1:].isdigit():
        pass
    else:
        digits = "".join(char for char in phone if char.isdigit())
        if digits.startswith("0") and len(digits) == 10:
            phone = "+254" + digits[1:]
        elif digits.startswith("254") and len(digits) == 12:
            phone = "+" + digits
        else:
            phone = ""
    if not phone:
        return jsonify({"error": "tenant_phone_invalid"}), 422
    try:
        send_whatsapp_message(phone, body)
    except ProviderNotConfigured as exc:
        return jsonify({"error": "provider_not_configured", "message": str(exc)}), 503
    except (ProviderRequestFailed, ValueError) as exc:
        return jsonify({"error": "message_delivery_failed", "message": str(exc)}), 502
    current_app.logger.info(
        "Tenant WhatsApp invitation sent property_id=%s tenant_id=%s lease_id=%s",
        property_row.id, tenant.id, lease.id,
    )
    return jsonify({"sent": True, "message": "WhatsApp message sent."}), 200


def _chat_rate_limited(customer_id):
    try:
        limit = max(1, int(current_app.config.get("CHATBOT_RATE_LIMIT", 20)))
        window = max(1, int(current_app.config.get("CHATBOT_RATE_WINDOW_SECONDS", 600)))
    except (TypeError, ValueError):
        limit, window = 20, 600
    now = time.monotonic()
    with _chat_rate_lock:
        queue = _chat_rates[customer_id]
        while queue and queue[0] < now - window:
            queue.popleft()
        if len(queue) >= limit:
            return True
        queue.append(now)
    return False


@integrations_bp.post("/chatbot/messages")
def chatbot_message():
    # Import at request time to avoid a circular import: mobile_api itself
    # delegates OTP delivery through this integration module.
    from .mobile_api import mobile_customer_token_required

    @mobile_customer_token_required
    def handle_authenticated_message():
        if g.mobile_customer is None:
            return jsonify({"error": "mobile_customer_required"}), 403
        if not current_app.config.get("OPENAI_API_KEY"):
            return jsonify({"error": "chatbot_unavailable"}), 503
        from ..services.openai_chat import ValidationError, validate_conversation

        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify({"error": "invalid_request"}), 400
        try:
            message, history = validate_conversation(payload.get("message"), payload.get("history"))
        except ValidationError as exc:
            return jsonify({"error": "invalid_request", "detail": str(exc)}), 400
        customer_id = g.mobile_customer.id
        if _chat_rate_limited(customer_id):
            return jsonify({"error": "rate_limited"}), 429
        try:
            reply = generate_openai_reply(message, history)
        except ProviderNotConfigured:
            return jsonify({"error": "chatbot_unavailable"}), 503
        except ProviderRequestFailed:
            return jsonify({"error": "chatbot_failed", "retryable": True}), 502
        return jsonify({"reply": reply}), 200

    return handle_authenticated_message()


def init_integrations(app, csrf=None):
    app.register_blueprint(integrations_bp)

    @app.cli.command("stk-reconcile")
    def stk_reconcile():
        from ..services.stk_payments import reconcile_pending
        print(f"reconciled {reconcile_pending()} STK attempts")
