"""Persistence models used by the authenticated mobile API."""

from datetime import datetime

from . import db


class MobileUser(db.Model):
    """Customer identity used by the UOMS mobile app, separate from staff users."""

    __tablename__ = "mobile_users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(120), nullable=False, unique=True, index=True)
    phone = db.Column(db.String(20), nullable=False, unique=True, index=True)
    phone_verified = db.Column(db.Boolean, nullable=False, default=False)
    email_verified = db.Column(db.Boolean, nullable=False, default=False)
    status = db.Column(db.String(20), nullable=False, default="active", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )
    last_login = db.Column(db.DateTime, nullable=True)
    additional_phones = db.relationship(
        "MobileUserPhone",
        back_populates="mobile_user",
        cascade="all, delete-orphan",
        order_by="MobileUserPhone.id",
    )


class MobileUserPhone(db.Model):
    """A customer's additional number, kept separate from workspace users."""

    __tablename__ = "mobile_user_phones"

    id = db.Column(db.Integer, primary_key=True)
    mobile_user_id = db.Column(
        db.Integer,
        db.ForeignKey("mobile_users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    phone = db.Column(db.String(20), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    mobile_user = db.relationship("MobileUser", back_populates="additional_phones")


class MobileUserDevice(db.Model):
    """Notification token registered to one signed-in mobile app identity."""

    __tablename__ = "mobile_user_devices"

    id = db.Column(db.Integer, primary_key=True)
    mobile_user_id = db.Column(
        db.Integer, db.ForeignKey("mobile_users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    token = db.Column(db.String(4096), nullable=False, unique=True, index=True)
    platform = db.Column(db.String(12), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )


class MobileConversation(db.Model):
    __tablename__ = "mobile_conversations"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id"), nullable=False, index=True
    )
    business_connection_id = db.Column(
        db.Integer,
        db.ForeignKey("business_connections.id"),
        nullable=False,
        index=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "business_connection_id", name="uq_mobile_conversation_user_connection"
        ),
    )


class MobileMessage(db.Model):
    __tablename__ = "mobile_messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("mobile_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class MobileQrNonce(db.Model):
    __tablename__ = "mobile_qr_nonces"

    id = db.Column(db.Integer, primary_key=True)
    nonce = db.Column(db.String(64), nullable=False, unique=True)
    token_digest = db.Column(db.String(64), nullable=False, unique=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id"), nullable=False, index=True
    )
    module_id = db.Column(db.Integer, db.ForeignKey("modules.id"), nullable=False)
    purpose = db.Column(db.String(16), nullable=False)
    amount = db.Column(db.String(32), nullable=True)
    currency = db.Column(db.String(3), nullable=True)
    description = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    consumed_at = db.Column(db.DateTime, nullable=True)


class MobilePayment(db.Model):
    __tablename__ = "mobile_payments"

    id = db.Column(db.Integer, primary_key=True)
    payer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id"), nullable=False, index=True
    )
    qr_nonce_id = db.Column(
        db.Integer,
        db.ForeignKey("mobile_qr_nonces.id"),
        nullable=False,
        unique=True,
    )
    amount = db.Column(db.Numeric(12, 2), nullable=False)
    currency = db.Column(db.String(3), nullable=False)
    status = db.Column(db.String(16), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class MobileOtpChallenge(db.Model):
    """Short-lived, phone-verified sign-in or registration challenge."""

    __tablename__ = "mobile_otp_challenges"

    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), nullable=False, unique=True, index=True)
    code_hash = db.Column(db.String(64), nullable=False)
    mode = db.Column(db.String(12), nullable=False)
    full_name = db.Column(db.String(50), nullable=True)
    email = db.Column(db.String(120), nullable=True)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)


class MobileBusinessJoinRequest(db.Model):
    """A customer request to connect with an organization across its domains."""

    __tablename__ = "mobile_business_join_requests"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    decision_message = db.Column(db.String(300), nullable=True)
    decided_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    decided_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User", foreign_keys=[user_id])
    organization = db.relationship("Organization")
    decided_by = db.relationship("User", foreign_keys=[decided_by_user_id])


class MobileCustomerNotification(db.Model):
    """Persisted app notifications for a signed-in customer."""

    __tablename__ = "mobile_customer_notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    title = db.Column(db.String(150), nullable=False)
    body = db.Column(db.String(500), nullable=False, default="")
    notification_type = db.Column(db.String(30), nullable=False, default="general")
    details = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    read_at = db.Column(db.DateTime, nullable=True)

    user = db.relationship("User")


class MobileUserBusinessJoinRequest(db.Model):
    """Business connection request owned by an independent mobile customer."""

    __tablename__ = "mobile_user_business_join_requests"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    mobile_user_id = db.Column(
        db.Integer, db.ForeignKey("mobile_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    decision_message = db.Column(db.String(300), nullable=True)
    decided_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    decided_at = db.Column(db.DateTime, nullable=True)

    mobile_user = db.relationship("MobileUser")
    organization = db.relationship("Organization")
    decided_by = db.relationship("User", foreign_keys=[decided_by_user_id])


class MobileUserNotification(db.Model):
    """Notification addressed to an independent mobile customer account."""

    __tablename__ = "mobile_user_notifications"

    id = db.Column(db.Integer, primary_key=True)
    mobile_user_id = db.Column(
        db.Integer, db.ForeignKey("mobile_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title = db.Column(db.String(150), nullable=False)
    body = db.Column(db.String(500), nullable=False, default="")
    notification_type = db.Column(db.String(30), nullable=False, default="general")
    details = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    read_at = db.Column(db.DateTime, nullable=True)

    mobile_user = db.relationship("MobileUser")


class MobileUserConversation(db.Model):
    """Business conversation belonging to an independent mobile customer."""

    __tablename__ = "mobile_user_conversations"

    id = db.Column(db.Integer, primary_key=True)
    mobile_user_id = db.Column(
        db.Integer, db.ForeignKey("mobile_users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id"), nullable=False, index=True
    )
    business_connection_id = db.Column(
        db.Integer, db.ForeignKey("business_connections.id"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow
    )

    __table_args__ = (
        db.UniqueConstraint(
            "mobile_user_id", "business_connection_id", name="uq_mobile_user_conversation_connection"
        ),
    )


class MobileUserMessage(db.Model):
    """Messages in a mobile-customer conversation, authored by customer or staff."""

    __tablename__ = "mobile_user_messages"

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("mobile_user_conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_mobile_user_id = db.Column(
        db.Integer, db.ForeignKey("mobile_users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sender_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
