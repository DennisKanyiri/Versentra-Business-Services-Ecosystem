"""Same-origin checks for browser requests that can change server state."""

from urllib.parse import urlsplit

from flask import abort, current_app, request


_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_EXTERNAL_OR_TOKEN_ENDPOINTS = frozenset({
    "integrations.daraja_stk_callback",
    "integrations.twilio_sms_status",
    "integrations.twilio_whatsapp_webhook",
    "integrations.chatbot_message",
    "retail.api_payments_callback",
    "retail.api_employee_payment_callback",
})


def _origin_host(value):
    if not value:
        return None
    try:
        parsed = urlsplit(value)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    return parsed.netloc.casefold()


def is_trusted_browser_mutation():
    """Require an exact host match for browser form and fetch mutations.

    The Flutter customer API authenticates with signed bearer tokens and is
    exempt from browser-origin checks. Third-party webhooks use their own
    callback token or provider signature and are also exempt.
    """
    endpoint = request.endpoint or ""
    if endpoint.startswith("mobile_api.") or endpoint in _EXTERNAL_OR_TOKEN_ENDPOINTS:
        return True

    supplied_origin = request.headers.get("Origin")
    if supplied_origin:
        candidate = _origin_host(supplied_origin)
    else:
        candidate = _origin_host(request.headers.get("Referer"))
    if not candidate or candidate != request.host.casefold():
        return False

    if current_app.config.get("UOMS_ENV") == "production":
        source = supplied_origin or request.headers.get("Referer", "")
        if urlsplit(source).scheme != "https":
            return False
    return True


def enforce_browser_request_origin():
    """Flask before-request hook. Return a 403 for untrusted mutations."""
    if request.method in _SAFE_METHODS or request.endpoint is None:
        return None
    if is_trusted_browser_mutation():
        return None
    abort(403, description="This request did not come from this application.")
