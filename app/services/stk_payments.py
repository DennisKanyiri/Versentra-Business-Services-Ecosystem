"""Daraja STK attempt lifecycle and confirmed-payment reconciliation."""

import logging
from datetime import datetime, timedelta
from decimal import Decimal

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from flask import current_app

from .. import db
from ..models.core.StkPushAttempt import StkPushAttempt
from ..services.integration_security import CredentialStorageUnavailable, decrypt_credentials, encrypt_credentials
from . import mpesa_daraja

log = logging.getLogger(__name__)
TERMINAL = {"posted", "failed", "cancelled", "rejected_mismatch"}
CANCELLED_CODES = {1032}


class ProviderUnavailable(RuntimeError):
    pass


class DuplicatePending(RuntimeError):
    pass


def start_attempt(*, relationship_id, customer_id, customer_type, property_id, lease_id, period,
                  amount, phone, account_reference, credentials,
                  attempt_kind="property_rent", organization_id=None,
                  workspace_owner_id=None, request_id=None,
                  request_fingerprint=None, checkout_selection=None):
    try:
        duplicate_window = max(1, int(current_app.config.get("STK_DUPLICATE_WINDOW_SECONDS", 90)))
    except (TypeError, ValueError):
        duplicate_window = 90
    cutoff = datetime.utcnow() - timedelta(seconds=duplicate_window)
    pending = StkPushAttempt.query.filter(
        StkPushAttempt.relationship_id == relationship_id,
        StkPushAttempt.customer_id == customer_id,
        StkPushAttempt.customer_type == customer_type,
        StkPushAttempt.attempt_kind == attempt_kind,
        StkPushAttempt.status.in_(("initiated", "pending", "awaiting_confirmation", "paid_unposted", "request_unknown")),
        StkPushAttempt.created_at >= cutoff,
    ).first()
    if pending is not None:
        raise DuplicatePending()

    amount_value = Decimal(str(amount)).quantize(Decimal("0.01"))
    encrypted_snapshot = encrypt_credentials(credentials)
    attempt = StkPushAttempt(
        relationship_id=relationship_id,
        customer_id=customer_id,
        customer_type=customer_type,
        property_id=property_id,
        lease_id=lease_id,
        period=period,
        amount=amount_value,
        account_reference=str(account_reference)[:64],
        phone_last4="".join(char for char in str(phone) if char.isdigit())[-4:],
        status="initiated",
        credentials_snapshot=encrypted_snapshot,
        attempt_kind=attempt_kind,
        organization_id=organization_id,
        workspace_owner_id=workspace_owner_id,
        request_id=request_id,
        request_fingerprint=request_fingerprint,
        checkout_selection=checkout_selection,
    )
    db.session.add(attempt)
    db.session.commit()  # keep the attempt before the external Daraja request
    attempt_id = attempt.id
    try:
        result = mpesa_daraja.initiate_stk_push(
            credentials=credentials,
            environment=credentials["environment"],
            transaction_type=credentials["transaction_type"],
            phone=phone,
            amount=amount_value,
            account_reference=account_reference,
            description=(
                "UOMS workspace subscription"
                if attempt_kind == "workspace_billing"
                else "Rent payment"
            ),
        )
    except (mpesa_daraja.DarajaError, ValueError, CredentialStorageUnavailable) as exc:
        row = db.session.get(StkPushAttempt, attempt_id)
        if row is not None:
            row.status = "failed"
            row.result_desc = str(exc)[:255]
            row.completed_at = datetime.utcnow()
            db.session.commit()
        raise ProviderUnavailable(str(exc)) from exc
    except Exception as exc:
        row = db.session.get(StkPushAttempt, attempt_id)
        if row is not None:
            row.status = "request_unknown"
            row.result_desc = "Daraja response could not be confirmed; reconciliation required."
            db.session.commit()
        log.exception("Unexpected error starting Daraja STK attempt id=%s.", attempt_id)
        raise ProviderUnavailable("The STK request could not be confirmed. Try again shortly.") from exc

    row = db.session.get(StkPushAttempt, attempt_id)
    row.status = "pending"
    row.checkout_request_id = result["checkout_request_id"]
    row.merchant_request_id = result["merchant_request_id"]
    row.result_desc = result["customer_message"][:255]
    try:
        db.session.commit()
    except SQLAlchemyError as exc:
        db.session.rollback()
        log.exception("Daraja accepted an STK request but the checkout reference was not saved.")
        raise ProviderUnavailable("The payment request was sent, but UOMS could not save its reference. Contact the property before retrying.") from exc
    return attempt_id, result


def _mark(attempt_id, status, **fields):
    row = db.session.get(StkPushAttempt, attempt_id)
    if row is None or row.status in TERMINAL:
        return
    row.status = status
    for key, value in fields.items():
        setattr(row, key, value)
    if status in TERMINAL:
        row.completed_at = datetime.utcnow()
    db.session.commit()


def handle_callback(payload):
    """Persist callbacks, verify successful amounts, then run an STK Query."""
    try:
        callback = mpesa_daraja.parse_callback(payload)
    except ValueError:
        log.warning("Rejected malformed Daraja callback payload.")
        return
    attempt = StkPushAttempt.query.filter_by(
        checkout_request_id=callback.checkout_request_id
    ).with_for_update().first()
    if attempt is None:
        log.warning("Daraja callback did not match a persisted STK attempt.")
        return
    attempt_id = attempt.id
    attempt.callback_count = (attempt.callback_count or 0) + 1
    db.session.commit()
    attempt = db.session.get(StkPushAttempt, attempt_id)
    if attempt is None or attempt.status in TERMINAL or attempt.status == "posted":
        return
    if callback.result_code != 0:
        _mark(
            attempt_id,
            "cancelled" if callback.result_code in CANCELLED_CODES else "failed",
            result_code=callback.result_code,
            result_desc=callback.result_desc,
        )
        return
    if callback.amount is None or not callback.receipt or callback.amount != Decimal(str(attempt.amount)).quantize(Decimal("0.01")):
        _mark(
            attempt_id,
            "rejected_mismatch",
            result_code=callback.result_code,
            result_desc="Confirmed amount or receipt did not match the request.",
        )
        return
    receipt_owner = StkPushAttempt.query.filter(
        StkPushAttempt.mpesa_receipt == callback.receipt,
        StkPushAttempt.id != attempt_id,
    ).first()
    if receipt_owner:
        _mark(attempt_id, "rejected_mismatch", result_code=0, result_desc="Duplicate M-PESA receipt.")
        return
    attempt.status = "awaiting_confirmation"
    attempt.result_code = 0
    attempt.result_desc = callback.result_desc[:255]
    attempt.mpesa_receipt = callback.receipt
    attempt.confirmed_amount = callback.amount
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        log.warning("Duplicate M-PESA receipt rejected for attempt=%s.", attempt_id)
        return
    confirm_and_post(attempt_id)


def confirm_and_post(attempt_id):
    attempt = db.session.get(StkPushAttempt, attempt_id)
    if attempt is None or attempt.status in TERMINAL or attempt.status == "posted":
        return
    if attempt.status not in {"awaiting_confirmation", "paid_unposted"}:
        return
    if not attempt.checkout_request_id or not attempt.mpesa_receipt or attempt.confirmed_amount is None:
        return
    try:
        credentials = decrypt_credentials(attempt.credentials_snapshot or "")
        confirmation = mpesa_daraja.query_stk_status(
            credentials=credentials,
            environment=credentials["environment"],
            checkout_request_id=attempt.checkout_request_id,
        )
    except (CredentialStorageUnavailable, mpesa_daraja.DarajaError):
        db.session.rollback()
        log.warning("M-PESA confirmation query failed for attempt=%s; it remains queued.", attempt_id)
        return
    if confirmation["response_code"] != "0" or not confirmation["result_code"]:
        return  # provider query is still processing
    if confirmation["result_code"] != "0":
        _mark(attempt_id, "failed", result_code=int(confirmation["result_code"]), result_desc=confirmation["result_desc"])
        return

    from ..routes.project_wiring import LedgerRejected, post_confirmed_rent_payment
    attempt = db.session.get(StkPushAttempt, attempt_id)
    try:
        if attempt.attempt_kind == "workspace_billing":
            from ..routes.billing import post_confirmed_workspace_billing_payment
            payment_id = post_confirmed_workspace_billing_payment(
                attempt,
                receipt=attempt.mpesa_receipt,
                amount=attempt.confirmed_amount,
                paid_at=datetime.utcnow(),
            )
        elif attempt.attempt_kind == "property_rent":
            payment_id = post_confirmed_rent_payment(
                attempt,
                receipt=attempt.mpesa_receipt,
                amount=attempt.confirmed_amount,
                paid_at=datetime.utcnow(),
            )
        else:
            raise LedgerRejected("The payment attempt type is unsupported.")
        attempt.status = "posted"
        attempt.posted_payment_id = str(payment_id)
        attempt.completed_at = datetime.utcnow()
        attempt.result_desc = "Payment confirmed and recorded."
        db.session.commit()
    except (LedgerRejected, SQLAlchemyError) as exc:
        db.session.rollback()
        attempt = db.session.get(StkPushAttempt, attempt_id)
        if attempt is not None:
            attempt.status = "paid_unposted"
            attempt.result_desc = "Payment confirmed by M-PESA; ledger reconciliation is required."
            db.session.commit()
        log.error("Confirmed STK payment needs ledger reconciliation attempt=%s reason=%s", attempt_id, str(exc)[:160])


def reconcile_pending(limit=50):
    rows = StkPushAttempt.query.filter(
        StkPushAttempt.status.in_(("awaiting_confirmation", "paid_unposted")),
        StkPushAttempt.checkout_request_id.isnot(None),
    ).order_by(StkPushAttempt.updated_at.asc()).limit(max(1, min(int(limit), 200))).all()
    for row in rows:
        try:
            confirm_and_post(row.id)
        except Exception:
            db.session.rollback()
            log.exception("STK reconciliation failed attempt=%s.", row.id)
    return len(rows)
