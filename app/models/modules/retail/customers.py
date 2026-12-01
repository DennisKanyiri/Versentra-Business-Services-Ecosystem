"""
Retail Customer

Represents a customer within the Retail & Commerce module.

The model stores retail-specific information such as customer number,
credit terms and account status.

A customer may exist without a UOMS login account. When connected to a
User, BusinessConnection allows the customer-facing application to expose
retail-specific services such as orders, receipts, payments, messages and
notifications.
"""

from datetime import datetime

from ... import db


class RetailCustomer(db.Model):
    __tablename__ = "retail_customers"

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

    connection_id = db.Column(
        db.Integer,
        db.ForeignKey("business_connections.id", ondelete="SET NULL"),
        nullable=True,
        unique=True,
        index=True,
    )

    customer_number = db.Column(
        db.String(50),
        nullable=False,
        index=True,
    )

    name = db.Column(
        db.String(150),
        nullable=False,
    )

    email = db.Column(db.String(120))
    phone = db.Column(db.String(20))

    credit_limit = db.Column(
        db.Float,
        default=0,
        nullable=False,
    )

    credit_enabled = db.Column(
        db.Boolean,
        default=False,
        nullable=False,
    )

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
        back_populates="retail_customers",
    )

    user = db.relationship(
        "User",
        back_populates="retail_customers",
    )

    connection = db.relationship(
    "BusinessConnection",
)