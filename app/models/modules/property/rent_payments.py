from datetime import datetime

from ... import db


class PropertyRentPayment(db.Model):
    __tablename__ = "property_rent_payments"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    lease_id = db.Column(db.Integer, db.ForeignKey("property_leases.id", ondelete="CASCADE"), nullable=False, index=True)
    amount = db.Column(db.Float, nullable=False)
    applied_amount = db.Column(db.Float, nullable=False, default=0)
    credit_issued = db.Column(db.Float, nullable=False, default=0)
    credit_used = db.Column(db.Float, nullable=False, default=0)
    credit_refunded = db.Column(db.Float, nullable=False, default=0)
    payment_type = db.Column(db.String(30), nullable=False, default="rent")
    period = db.Column(db.String(40), nullable=False, index=True)
    payment_date = db.Column(db.Date, nullable=False)
    method = db.Column(db.String(40), nullable=False)
    reference = db.Column(db.String(120))
    surplus_action = db.Column(db.String(20), nullable=False, default="carry")
    late_fee_amount = db.Column(db.Float, nullable=False, default=0)
    late_fee_waived = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    lease = db.relationship("PropertyLease", back_populates="payments")
