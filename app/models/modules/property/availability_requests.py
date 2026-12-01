"""Customer requests to be notified about a specific rental unit."""

from datetime import datetime

from ... import db


class PropertyAvailabilityRequest(db.Model):
    __tablename__ = "property_availability_requests"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    access_token_hash = db.Column(db.String(64), nullable=False, unique=True)

    property_id = db.Column(
        db.Integer,
        db.ForeignKey("properties.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("property_units.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requester_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    requester_mobile_user_id = db.Column(
        db.Integer,
        db.ForeignKey("mobile_users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    requester_name = db.Column(db.String(150), nullable=False)
    requester_phone = db.Column(db.String(30), nullable=False, index=True)
    requester_email = db.Column(db.String(120), nullable=False)

    # requested -> available | not_available; available -> assigned | cancelled
    status = db.Column(db.String(30), nullable=False, default="requested", index=True)
    reviewed_by_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_tenant_id = db.Column(
        db.Integer,
        db.ForeignKey("property_tenants.id", ondelete="SET NULL"),
        nullable=True,
    )
    assigned_lease_id = db.Column(
        db.Integer,
        db.ForeignKey("property_leases.id", ondelete="SET NULL"),
        nullable=True,
    )
    decision_message = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    decided_at = db.Column(db.DateTime, nullable=True)
    assigned_at = db.Column(db.DateTime, nullable=True)

    property = db.relationship("Property")
    unit = db.relationship("PropertyUnit")
    requester = db.relationship("User", foreign_keys=[requester_user_id])
    requester_mobile_user = db.relationship("MobileUser", foreign_keys=[requester_mobile_user_id])
    reviewer = db.relationship("User", foreign_keys=[reviewed_by_user_id])
    assigned_tenant = db.relationship("Tenant")
    assigned_lease = db.relationship("PropertyLease", foreign_keys=[assigned_lease_id])

    __table_args__ = (
        db.Index(
            "ix_property_availability_property_status_created",
            "property_id",
            "status",
            "created_at",
        ),
    )
