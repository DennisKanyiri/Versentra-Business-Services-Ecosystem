"""Safaricom Daraja STK Push and Query calls using property-scoped credentials."""

import base64
import hashlib
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

import requests
from flask import current_app

log = logging.getLogger(__name__)
_token_cache = {}
_token_lock = threading.Lock()


class DarajaError(RuntimeError):
    pass


@dataclass(frozen=True)
class CallbackResult:
    checkout_request_id: str
    result_code: int
    result_desc: str
    amount: Decimal | None
    receipt: str | None


def _base_url(environment):
    return (
        "https://api.safaricom.co.ke"
        if environment == "production"
        else "https://sandbox.safaricom.co.ke"
    )


def _timeout():
    return (
        float(current_app.config.get("DARAJA_CONNECT_TIMEOUT_SECONDS", 4)),
        float(current_app.config.get("DARAJA_READ_TIMEOUT_SECONDS", 12)),
    )


def _request_json(method, url, **kwargs):
    kwargs.setdefault("timeout", _timeout())
    try:
        response = requests.request(method, url, **kwargs)
    except requests.RequestException as exc:
        raise DarajaError("Daraja could not be reached.") from exc
    if not 200 <= response.status_code < 300:
        log.warning("Daraja returned HTTP %s.", response.status_code)
        raise DarajaError("Daraja rejected the request.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise DarajaError("Daraja returned an invalid response.") from exc
    if not isinstance(payload, dict):
        raise DarajaError("Daraja returned an invalid response.")
    return payload


def get_access_token(credentials, environment):
    required = ("consumer_key", "consumer_secret")
    if any(not credentials.get(key) for key in required):
        raise DarajaError("This property's Daraja API credentials are incomplete.")
    cache_key = hashlib.sha256(
        f"{environment}:{credentials['consumer_key']}:{credentials['consumer_secret']}".encode()
    ).hexdigest()
    now = time.monotonic()
    with _token_lock:
        cached = _token_cache.get(cache_key)
        if cached and cached[1] > now:
            return cached[0]
    payload = _request_json(
        "GET",
        f"{_base_url(environment)}/oauth/v1/generate?grant_type=client_credentials",
        auth=(credentials["consumer_key"], credentials["consumer_secret"]),
    )
    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise DarajaError("Daraja did not issue an access token.")
    try:
        ttl = max(30, int(payload.get("expires_in", 300)) - 30)
    except (TypeError, ValueError):
        ttl = 270
    with _token_lock:
        _token_cache[cache_key] = (token, now + ttl)
    return token


def _credential_password(credentials, timestamp):
    material = f"{credentials['shortcode']}{credentials['passkey']}{timestamp}"
    return base64.b64encode(material.encode("utf-8")).decode("ascii")


def _phone_msisdn(phone):
    digits = "".join(char for char in str(phone) if char.isdigit())
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif digits.startswith("254") and len(digits) == 12:
        pass
    elif len(digits) == 9:
        digits = "254" + digits
    else:
        return None
    return digits if digits.startswith("254") and len(digits) == 12 else None


def _callback_url():
    base = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
    token = current_app.config.get("DARAJA_CALLBACK_TOKEN", "")
    if not base or not token:
        raise DarajaError("Configure PUBLIC_BASE_URL and DARAJA_CALLBACK_TOKEN before enabling STK Push.")
    parsed = urlparse(base)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise DarajaError("PUBLIC_BASE_URL must be an absolute HTTP(S) URL.")
    if current_app.config.get("UOMS_ENV") == "production" and parsed.scheme != "https":
        raise DarajaError("PUBLIC_BASE_URL must use HTTPS in production.")
    return f"{base}/api/v1/integrations/daraja/stk/callback/{token}"


def initiate_stk_push(*, credentials, environment, transaction_type, phone, amount, account_reference, description):
    msisdn = _phone_msisdn(phone)
    if not msisdn:
        raise ValueError("Enter a valid Kenyan mobile number.")
    try:
        whole_amount = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError("Enter a valid payment amount.") from None
    maximum = Decimal(str(current_app.config.get("DARAJA_MAX_AMOUNT", 150000)))
    if not whole_amount.is_finite() or whole_amount <= 0 or whole_amount != whole_amount.to_integral_value() or whole_amount > maximum:
        raise ValueError("M-PESA STK Push requires a whole-shilling amount within the configured limit.")
    if not credentials.get("passkey") or not credentials.get("shortcode"):
        raise DarajaError("This property's Daraja payment credentials are incomplete.")
    if transaction_type not in {"paybill", "till"}:
        raise ValueError("Choose PayBill or Till for this property's payment type.")
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    shortcode = str(credentials["shortcode"])
    access_token = get_access_token(credentials, environment)
    api_transaction_type = "CustomerBuyGoodsOnline" if transaction_type == "till" else "CustomerPayBillOnline"
    reference = "UOMS" + "".join(char for char in str(account_reference) if char.isalnum())
    reference = reference[:12] or "UOMSRENT"
    desc = "".join(char for char in str(description) if char.isalnum() or char.isspace()).strip()[:13] or "Rent"
    payload = _request_json(
        "POST",
        f"{_base_url(environment)}/mpesa/stkpush/v1/processrequest",
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json={
            "BusinessShortCode": shortcode,
            "Password": _credential_password(credentials, timestamp),
            "Timestamp": timestamp,
            "TransactionType": api_transaction_type,
            "Amount": int(whole_amount),
            "PartyA": msisdn,
            "PartyB": shortcode,
            "PhoneNumber": msisdn,
            "CallBackURL": _callback_url(),
            "AccountReference": reference,
            "TransactionDesc": desc,
        },
    )
    if str(payload.get("ResponseCode", "")) != "0":
        raise DarajaError(str(payload.get("ResponseDescription") or "Daraja did not accept the STK request.")[:200])
    checkout_id = payload.get("CheckoutRequestID")
    merchant_id = payload.get("MerchantRequestID")
    if not checkout_id or not merchant_id:
        raise DarajaError("Daraja did not return a payment request reference.")
    return {
        "checkout_request_id": str(checkout_id),
        "merchant_request_id": str(merchant_id),
        "customer_message": str(payload.get("CustomerMessage") or "Check your phone to complete the M-PESA payment.")[:255],
    }


def query_stk_status(*, credentials, environment, checkout_request_id):
    token = get_access_token(credentials, environment)
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    shortcode = str(credentials["shortcode"])
    result = _request_json(
        "POST",
        f"{_base_url(environment)}/mpesa/stkpushquery/v1/query",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "BusinessShortCode": shortcode,
            "Password": _credential_password(credentials, timestamp),
            "Timestamp": timestamp,
            "CheckoutRequestID": checkout_request_id,
        },
    )
    return {
        "response_code": str(result.get("ResponseCode", "")),
        "result_code": str(result.get("ResultCode", "")),
        "result_desc": str(result.get("ResultDesc") or result.get("ResponseDescription") or "")[:255],
    }


def parse_callback(payload):
    try:
        body = payload["Body"]["stkCallback"]
        checkout_id = str(body["CheckoutRequestID"])
        result_code = int(body["ResultCode"])
        result_desc = str(body.get("ResultDesc") or "")[:255]
    except (KeyError, TypeError, ValueError):
        raise ValueError("Malformed Daraja callback.") from None
    amount = None
    receipt = None
    metadata = body.get("CallbackMetadata", {}).get("Item", []) if isinstance(body.get("CallbackMetadata"), dict) else []
    if isinstance(metadata, list):
        for item in metadata:
            if not isinstance(item, dict):
                continue
            name = item.get("Name")
            value = item.get("Value")
            if name == "Amount":
                try:
                    amount = Decimal(str(value)).quantize(Decimal("0.01"))
                except (InvalidOperation, TypeError, ValueError):
                    amount = None
            elif name == "MpesaReceiptNumber" and value:
                receipt = str(value).strip()[:32]
    return CallbackResult(checkout_id, result_code, result_desc, amount, receipt)
