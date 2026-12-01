from datetime import datetime

from .. import db


class UserPreference(db.Model):
    __tablename__ = "user_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )
    dashboard_view = db.Column(db.String(20), nullable=True)
    dashboard_module_id = db.Column(
        "default_dashboard_module_id",
        db.Integer,
        db.ForeignKey("modules.id"),
        nullable=True,
    )
    remember_me = db.Column(db.Boolean, nullable=False, default=False)
    notification_preferences = db.Column(db.JSON, nullable=False, default=dict)
    auth_version = db.Column(db.Integer, nullable=False, default=0)
    last_totp_counter = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow,
    )


class WorkspaceNotification(db.Model):
    __tablename__ = "workspace_notifications"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    actor_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True,
    )
    event_type = db.Column(db.String(80), nullable=False, index=True)
    message = db.Column(db.String(500), nullable=False)
    details = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
