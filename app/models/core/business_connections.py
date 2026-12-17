"""
Business Connections

Represents the relationship between a UOMS customer identity and an Organization.

A connection answers the cross-module question:

    "How is this user related to this business?"

The specific domain relationship is stored by the relevant module.

Examples:

    Property Management -> Tenant
    Retail & Commerce   -> Customer
    Construction        -> Supplier
    Hospitality         -> Guest
    Education           -> Student

This model is intentionally generic so that the mobile application can
retrieve all relationships through one API without needing to know the
internal models of each UOMS module.

A workspace User or mobile customer may have multiple connections to one
organization, for example:

    Customer identity
      -> Tenant
      -> Retail Customer

Each connection identifies the module and relationship type.

A connection may exist without a linked account. In that case both identity
references are NULL until the customer creates an account and accepts or
establishes the connection.
"""

from datetime import datetime
from enum import Enum

from .. import db


class ConnectionStatus(Enum):
    PENDING = "Pending"
    ACTIVE = "Active"
    SUSPENDED = "Suspended"
    REVOKED = "Revoked"


class BusinessConnection(db.Model):
    __tablename__ = "business_connections"

    id = db.Column(db.Integer, primary_key=True)

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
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

    # Hash of the phone-held customer credential for this single connection.
    # The raw capability is returned once and is never persisted server-side.
    mobile_access_token_hash = db.Column(
        db.String(64), nullable=True, unique=True, index=True
    )

    module_id = db.Column(
        db.Integer,
        db.ForeignKey("modules.id"),
        nullable=False,
        index=True,
    )

    # Examples:
    # tenant
    # customer
    # supplier
    # guest
    # student
    relationship_type = db.Column(
        db.String(50),
        nullable=False,
        index=True,
    )

    status = db.Column(
        db.Enum(ConnectionStatus),
        default=ConnectionStatus.PENDING,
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
        back_populates="business_connections",
    )

    user = db.relationship(
        "User",
        back_populates="business_connections",
    )

    mobile_user = db.relationship("MobileUser", foreign_keys=[mobile_user_id])

    module = db.relationship(
        "Module",
        back_populates="business_connections",
    )
