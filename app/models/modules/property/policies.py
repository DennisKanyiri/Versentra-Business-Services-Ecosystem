from datetime import datetime

from ... import db


class PropertyPolicy(db.Model):
    """Property-wide lease, deposit and customer payment instructions."""

    __tablename__ = "property_policies"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(
        db.Integer,
        db.ForeignKey("properties.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    configuration = db.Column(db.JSON, nullable=False, default=dict)
    is_configured = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    property = db.relationship("Property", backref=db.backref("policy", uselist=False, cascade="all, delete-orphan"))


class PropertyLeasePolicySnapshot(db.Model):
    """Terms applied when a tenant is assigned to a unit."""

    __tablename__ = "property_lease_policy_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    lease_id = db.Column(
        db.Integer,
        db.ForeignKey("property_leases.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    first_month_rent_due = db.Column(db.Float, nullable=False, default=0)
    deposit_due = db.Column(db.Float, nullable=False, default=0)
    initial_total_due = db.Column(db.Float, nullable=False, default=0)
    configuration_snapshot = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    lease = db.relationship("PropertyLease", backref=db.backref("policy_snapshot", uselist=False, cascade="all, delete-orphan"))
