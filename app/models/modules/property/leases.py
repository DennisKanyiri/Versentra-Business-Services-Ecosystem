from datetime import datetime

from ... import db


class PropertyLease(db.Model):
    __tablename__ = "property_leases"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("property_units.id", ondelete="CASCADE"), nullable=False, index=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("property_tenants.id", ondelete="RESTRICT"), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date)
    rent = db.Column(db.Float, nullable=False)
    deposit = db.Column(db.Float, nullable=False, default=0)
    service_charge = db.Column(db.Float, nullable=False, default=0)
    payment_frequency = db.Column(db.String(30), nullable=False, default="Monthly")
    payment_due_day = db.Column(db.Integer, nullable=False, default=5)
    grace_period_days = db.Column(db.Integer, nullable=False, default=5)
    notice_period_days = db.Column(db.Integer, nullable=False, default=30)
    occupant_count = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(30), nullable=False, default="active", index=True)
    terminated_at = db.Column(db.DateTime)
    renewed_from_id = db.Column(db.Integer, db.ForeignKey("property_leases.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    property = db.relationship("Property")
    unit = db.relationship("PropertyUnit", back_populates="leases")
    tenant = db.relationship("Tenant", back_populates="leases")
    payments = db.relationship("PropertyRentPayment", back_populates="lease", cascade="all, delete-orphan")
    renewed_from = db.relationship("PropertyLease", remote_side=[id], foreign_keys=[renewed_from_id])
