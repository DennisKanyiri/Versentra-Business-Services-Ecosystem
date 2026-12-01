from datetime import date, datetime

from .. import db


class FinanceTransaction(db.Model):
    """Organization-owned ledger entries recorded directly in Finance."""

    __tablename__ = "finance_transactions"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    module_id = db.Column(
        db.Integer, db.ForeignKey("modules.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    unit_id = db.Column(db.String(80), nullable=False, default="")
    unit_name = db.Column(db.String(180), nullable=False, default="Organization-wide")
    transaction_type = db.Column(db.String(20), nullable=False, index=True)
    category = db.Column(db.String(80), nullable=False)
    description = db.Column(db.String(500), nullable=False)
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    currency = db.Column(db.String(8), nullable=False, default="KES")
    source = db.Column(db.String(180), nullable=False, default="")
    destination = db.Column(db.String(180), nullable=False, default="")
    payment_method = db.Column(db.String(40), nullable=False, default="Unspecified")
    status = db.Column(db.String(24), nullable=False, default="Pending", index=True)
    transaction_date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    created_by_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    organization = db.relationship("Organization")
    module = db.relationship("Module")
    created_by = db.relationship("User")
