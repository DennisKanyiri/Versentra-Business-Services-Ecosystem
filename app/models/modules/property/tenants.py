"""
Property Tenant

Represents a tenant within the Property Management module.

A tenant may or may not have a UOMS workspace User or mobile customer account.

When a tenant has an account, the corresponding identity field links the
tenant to that account and BusinessConnection allows the mobile application
to recognize the tenant relationship.

Tenant-specific information belongs here, while authentication and global
identity remain in the User model.

Tenant -> Property/Unit/Lease relationships are specific to Property
Management.
"""

from datetime import datetime

from ... import db


class Tenant(db.Model):
    __tablename__ = "property_tenants"

    id = db.Column(db.Integer, primary_key=True)

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id"),
        nullable=False,
        index=True,
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    mobile_user_id = db.Column(
        db.Integer,
        db.ForeignKey("mobile_users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    connection_id = db.Column(
        db.Integer,
        db.ForeignKey("business_connections.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        index=True,
    )

    # Module-specific identity
    tenant_number = db.Column(
        db.String(50),
        nullable=False,
        index=True,
    )
    public_id = db.Column(db.String(50), nullable=True, unique=True, index=True)
    unit_reference = db.Column(db.String(255))
    invitation_code = db.Column(db.String(100), unique=True)

    legal_name = db.Column(
        db.String(150),
        nullable=False,
    )

    email = db.Column(db.String(120))
    phone = db.Column(db.String(20))
    id_number = db.Column(db.String(80))
    emergency_contact = db.Column(db.String(255))
    employer = db.Column(db.String(150))
    archived_at = db.Column(db.DateTime)

    status = db.Column(
        db.String(30),
        default="Active",
        nullable=False,
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    organization = db.relationship(
        "Organization",
        back_populates="property_tenants",
    )

    user = db.relationship(
        "User",
        back_populates="property_tenants",
    )

    mobile_user = db.relationship("MobileUser", foreign_keys=[mobile_user_id])

    connection = db.relationship(
    "BusinessConnection",
)

    leases = db.relationship("PropertyLease", back_populates="tenant")

    __table_args__ = (
        db.UniqueConstraint("organization_id", "tenant_number", name="uq_property_tenant_org_number"),
    )
