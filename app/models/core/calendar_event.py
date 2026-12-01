from datetime import datetime

from .. import db


class CalendarEvent(db.Model):
    """Organization-owned calendar activity, optionally scoped to a module/unit."""

    __tablename__ = "calendar_events"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("modules.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    unit_id = db.Column(db.String(80), nullable=False, default="")
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text, nullable=False, default="")
    starts_at = db.Column(db.DateTime, nullable=False, index=True)
    ends_at = db.Column(db.DateTime, nullable=False)
    category = db.Column(db.String(40), nullable=False, default="general")
    status = db.Column(db.String(30), nullable=False, default="scheduled")
    color = db.Column(db.String(7), nullable=False, default="#2563eb")
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    organization = db.relationship("Organization")
    module = db.relationship("Module")
    created_by = db.relationship("User")
