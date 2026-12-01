"""Property-scoped M-PESA Daraja settings.

Only the non-secret settings are stored as ordinary columns. Daraja keys and
passkeys are Fernet-encrypted before persistence and are never serialized to
the dashboard or mobile APIs.
"""

from datetime import datetime

from .. import db


class StkPushConfiguration(db.Model):
    __tablename__ = "property_stk_push_configurations"

    id = db.Column(db.Integer, primary_key=True)
    property_id = db.Column(
        db.Integer,
        db.ForeignKey("properties.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    environment = db.Column(db.String(16), nullable=False, default="sandbox")
    transaction_type = db.Column(db.String(16), nullable=False, default="paybill")
    shortcode = db.Column(db.String(16), nullable=False)
    consumer_key_encrypted = db.Column(db.Text, nullable=False)
    consumer_secret_encrypted = db.Column(db.Text, nullable=False)
    passkey_encrypted = db.Column(db.Text, nullable=False)
    enabled = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    property = db.relationship("Property", backref=db.backref(
        "stk_push_configuration", uselist=False, cascade="all, delete-orphan"
    ))
