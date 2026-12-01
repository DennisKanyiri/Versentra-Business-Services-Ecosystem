from datetime import datetime

from .. import db


class SavedReport(db.Model):
    """Persisted report snapshot owned by an organization."""

    __tablename__ = "saved_reports"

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
    report_type = db.Column(db.String(40), nullable=False, index=True)
    title = db.Column(db.String(180), nullable=False)
    scope_label = db.Column(db.String(180), nullable=False)
    period_label = db.Column(db.String(80), nullable=False)
    period_start = db.Column(db.Date, nullable=False)
    period_end = db.Column(db.Date, nullable=False)
    export_format = db.Column(db.String(12), nullable=False)
    snapshot = db.Column(db.JSON, nullable=False, default=dict)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    organization = db.relationship("Organization")
    module = db.relationship("Module")
    created_by = db.relationship("User")
