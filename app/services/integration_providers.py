"""Thin HTTP adapters for Resend and Twilio.

These functions are the only provider boundary used by the application. They
read secrets from Flask configuration and never log request bodies or keys.
"""

import logging
import re

import requests
from flask import current_app

log = logging.getLogger(__name__)


class ProviderNotConfigured(RuntimeError):
    pass


class ProviderRequestFailed(RuntimeError):
    pass


def _is_production():
    return current_app.config.get("UOMS_ENV", "development") == "production"


def _dev_otp(channel, recipient, code):
    if _is_production():
        raise ProviderNotConfigured(f"No {channel} delivery provider is configured.")
    masked = recipient[-4:] if recipient else "unknown"
    current_app.logger.warning(
        "[UOMS %s verification] recipient ending %s code=%s", channel, masked, code
    )
    return {"sent": True, "delivery": "console"}


def _resend_email(*, recipient, subject, html, text_body=None):
    api_key = current_app.config.get("RESEND_API_KEY", "")
    sender = current_app.config.get("RESEND_FROM_EMAIL", "")
    if not api_key or not sender:
        raise ProviderNotConfigured("Configure RESEND_API_KEY and RESEND_FROM_EMAIL.")
    payload = {"from": sender, "to": [recipient], "subject": subject, "html": html}
    if text_body:
        payload["text"] = text_body
    try:
        response = requests.post(
            "https://api.resend.com/emails",
            json=payload,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            timeout=float(current_app.config.get("RESEND_TIMEOUT_SECONDS", 8)),
        )
    except requests.RequestException as exc:
        raise ProviderRequestFailed("Resend could not be reached.") from exc
    if not 200 <= response.status_code < 300:
        log.warning("Resend returned HTTP %s.", response.status_code)
        raise ProviderRequestFailed("Email delivery failed.")
    try:
        return response.json()
    except ValueError:
        return {"sent": True}


def send_registration_otp(email, code):
    """Send registration code via Resend, or print it in development only."""
    if not current_app.config.get("RESEND_API_KEY") or not current_app.config.get("RESEND_FROM_EMAIL"):
        return _dev_otp("email", email, code)
    return _resend_email(
        recipient=email,
        subject="Your UOMS verification code",
        html=(
            "<h2>Email verification</h2>"
            f"<p>Your UOMS verification code is <strong>{code}</strong>.</p>"
            "<p>It expires in 10 minutes. If you did not request it, ignore this email.</p>"
        ),
        text_body=f"Your UOMS verification code is {code}. It expires in 10 minutes.",
    )


def _twilio_credentials():
    sid = current_app.config.get("TWILIO_ACCOUNT_SID", "")
    token = current_app.config.get("TWILIO_AUTH_TOKEN", "")
    if not sid or not token:
        raise ProviderNotConfigured("Configure TWILIO_ACCOUNT_SID and TWILIO_AUTH_TOKEN.")
    if not re.fullmatch(r"AC[0-9a-fA-F]{32}", sid):
        raise ProviderNotConfigured("TWILIO_ACCOUNT_SID is not configured correctly.")
    return sid, token


def _twilio_send(*, to, body, whatsapp=False):
    sid, token = _twilio_credentials()
    if not re.fullmatch(r"\+[1-9]\d{7,14}", to):
        raise ValueError("A valid E.164 phone number is required.")
    if whatsapp:
        sender = current_app.config.get("TWILIO_WHATSAPP_FROM", "")
        if not sender.startswith("whatsapp:+"):
            raise ProviderNotConfigured("Configure TWILIO_WHATSAPP_FROM with the Twilio WhatsApp sender.")
        from_number = sender
        to_number = f"whatsapp:{to}"
    else:
        sender = current_app.config.get("TWILIO_SMS_FROM", "")
        messaging_service = current_app.config.get("TWILIO_MESSAGING_SERVICE_SID", "")
        if not sender and not messaging_service:
            raise ProviderNotConfigured("Configure TWILIO_SMS_FROM or TWILIO_MESSAGING_SERVICE_SID.")
        from_number = sender
        to_number = to
    data = {"To": to_number, "Body": body}
    if not whatsapp and current_app.config.get("TWILIO_MESSAGING_SERVICE_SID"):
        data["MessagingServiceSid"] = current_app.config["TWILIO_MESSAGING_SERVICE_SID"]
    else:
        data["From"] = from_number
    try:
        response = requests.post(
            f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
            data=data,
            auth=(sid, token),
            timeout=float(current_app.config.get("TWILIO_TIMEOUT_SECONDS", 8)),
        )
    except requests.RequestException as exc:
        raise ProviderRequestFailed("Twilio could not be reached.") from exc
    if not 200 <= response.status_code < 300:
        log.warning("Twilio returned HTTP %s for %s delivery.", response.status_code, "WhatsApp" if whatsapp else "SMS")
        raise ProviderRequestFailed("Message delivery failed.")
    try:
        return response.json()
    except ValueError:
        return {"sent": True}


def send_mobile_otp(phone, code):
    """Send SMS verification through Twilio; development fallback prints once."""
    if not current_app.config.get("TWILIO_ACCOUNT_SID") or not current_app.config.get("TWILIO_AUTH_TOKEN"):
        return _dev_otp("mobile", phone, code)
    return _twilio_send(
        to=phone,
        body=f"Your UOMS verification code is {code}. It expires in 10 minutes.",
    )


def send_whatsapp_message(phone, body):
    if not isinstance(body, str) or not body.strip() or len(body) > 1600:
        raise ValueError("WhatsApp message must contain 1 to 1600 characters.")
    return _twilio_send(to=phone, body=body.strip(), whatsapp=True)


def generate_openai_reply(message, history):
    """Send a validated chat turn to OpenAI without storing it in UOMS."""
    api_key = current_app.config.get("OPENAI_API_KEY", "")
    if not api_key:
        raise ProviderNotConfigured("Configure OPENAI_API_KEY to enable the chatbot.")
    model = current_app.config.get("OPENAI_MODEL", "")
    if not model:
        raise ProviderNotConfigured("Configure OPENAI_MODEL to enable the chatbot.")
    input_items = []
    for item in history:
        input_items.append({
            "role": item["role"],
            "content": [{"type": "input_text", "text": item["content"]}],
        })
    input_items.append({
        "role": "user",
        "content": [{"type": "input_text", "text": message}],
    })
    try:
        response = requests.post(
            "https://api.openai.com/v1/responses",
            json={"model": model, "input": input_items, "store": False},
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            timeout=float(current_app.config.get("OPENAI_TIMEOUT_SECONDS", 20)),
        )
    except requests.RequestException as exc:
        raise ProviderRequestFailed("OpenAI could not be reached.") from exc
    if not 200 <= response.status_code < 300:
        log.warning("OpenAI returned HTTP %s.", response.status_code)
        raise ProviderRequestFailed("Chat response generation failed.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderRequestFailed("OpenAI returned an invalid response.") from exc
    text_parts = []
    for item in payload.get("output", []):
        for part in item.get("content", []):
            if part.get("type") == "output_text" and isinstance(part.get("text"), str):
                text_parts.append(part["text"])
    reply = "\n".join(text_parts).strip()
    if not reply:
        raise ProviderRequestFailed("OpenAI returned an empty response.")
    return reply
