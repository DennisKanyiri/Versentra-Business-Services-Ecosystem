from datetime import datetime

from .. import db


class WorkspaceBillingSupportRequest(db.Model):
    """Persist owner reports about billing and workspace access problems."""

    __tablename__ = "workspace_billing_support_requests"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    opened_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    opened_by_name = db.Column(db.String(120), nullable=False)
    opened_by_email = db.Column(db.String(120), nullable=False)
    message = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), nullable=False, default="open", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    resolved_at = db.Column(db.DateTime, nullable=True)

    organization = db.relationship("Organization")
    opened_by = db.relationship("User")
