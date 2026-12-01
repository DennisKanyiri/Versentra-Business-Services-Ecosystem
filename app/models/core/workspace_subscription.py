from datetime import datetime

from .. import db


class WorkspaceSubscription(db.Model):
    """Persist the current organization-wide billing configuration snapshot."""

    __tablename__ = "workspace_subscriptions"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    configuration = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    organization = db.relationship(
        "Organization",
        backref=db.backref("workspace_subscription", uselist=False, cascade="all, delete-orphan"),
    )
