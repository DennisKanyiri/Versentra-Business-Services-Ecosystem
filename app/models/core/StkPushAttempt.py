"""StkPushAttempt: why a new model.
- PropertyRentPayment is the authoritative ledger and must only receive CONFIRMED payments,
  so it cannot hold initiated/pending/failed prompts or the CheckoutRequestID lifecycle.
- MobilePayment belongs to the simulated QR flow; its lifecycle was not shown to fit.
Columns carry only what is needed to bind a callback to what we asked for."""
from datetime import datetime

from .. import db


class StkPushAttempt(db.Model):
    __tablename__ = "stk_push_attempts"

    id = db.Column(db.Integer, primary_key=True)
    # The existing draft table used these ids without FKs. Keep those columns
    # stable for existing databases; new attempts also store explicit scope.
    relationship_id = db.Column(db.Integer, nullable=False, index=True)
    customer_id = db.Column(db.Integer, nullable=False, index=True)
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    account_reference = db.Column(db.String(64), nullable=False)
    phone_last4 = db.Column(db.String(4), nullable=False)
    # initiated | pending | awaiting_confirmation | paid_unposted | posted | failed | cancelled | rejected_mismatch
    status = db.Column(db.String(24), nullable=False, default="initiated", index=True)
    checkout_request_id = db.Column(db.String(64), unique=True, nullable=True)
    merchant_request_id = db.Column(db.String(64), nullable=True)
    result_code = db.Column(db.Integer, nullable=True)
    result_desc = db.Column(db.String(255), nullable=True)
    mpesa_receipt = db.Column(db.String(32), unique=True, nullable=True)
    confirmed_amount = db.Column(db.Numeric(12, 2), nullable=True)
    posted_payment_id = db.Column(db.String(64), nullable=True)
    callback_count = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at = db.Column(db.DateTime, nullable=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id", ondelete="SET NULL"), nullable=True, index=True)
    lease_id = db.Column(db.Integer, db.ForeignKey("property_leases.id", ondelete="SET NULL"), nullable=True, index=True)
    period = db.Column(db.String(40), nullable=True, index=True)
    credentials_snapshot = db.Column(db.Text, nullable=True)
    customer_type = db.Column(db.String(20), nullable=True)
    attempt_kind = db.Column(db.String(30), nullable=False, default="property_rent", index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    workspace_owner_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    request_id = db.Column(db.String(80), nullable=True, index=True)
    request_fingerprint = db.Column(db.String(64), nullable=True)
    checkout_selection = db.Column(db.JSON, nullable=True)
