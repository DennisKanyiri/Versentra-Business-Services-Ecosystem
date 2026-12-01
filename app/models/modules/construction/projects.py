"""Persistent construction projects and their site-scoped operational records."""

from datetime import datetime

from ... import db


class ConstructionSite(db.Model):
    __tablename__ = "construction_sites"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_code = db.Column(db.String(60), nullable=True)
    name = db.Column(db.String(180), nullable=False)
    client = db.Column(db.String(180), nullable=True)
    project_type = db.Column(db.String(60), nullable=False, default="residential")
    description = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(30), nullable=False, default="planning", index=True)
    manager = db.Column(db.String(150), nullable=True)
    location = db.Column(db.String(255), nullable=False)
    latitude = db.Column(db.Float, nullable=False)
    longitude = db.Column(db.Float, nullable=False)
    start_date = db.Column(db.Date, nullable=True)
    expected_completion = db.Column(db.Date, nullable=True)
    actual_start_date = db.Column(db.Date, nullable=True)
    actual_completion = db.Column(db.Date, nullable=True)
    progress = db.Column(db.Float, nullable=False, default=0)
    current_phase = db.Column(db.String(120), nullable=True)
    contract_value = db.Column(db.Float, nullable=False, default=0)
    budget = db.Column(db.Float, nullable=False, default=0)
    contingency = db.Column(db.Float, nullable=False, default=0)
    budget_currency = db.Column(db.String(12), nullable=False, default="KSh")
    payment_terms = db.Column(db.String(255), nullable=True)
    client_contact = db.Column(db.String(180), nullable=True)
    supervisor = db.Column(db.String(150), nullable=True)
    foreman_employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="SET NULL"), nullable=True, index=True)
    is_configured = db.Column(db.Boolean, nullable=False, default=False, index=True)
    notes = db.Column(db.Text, nullable=True)
    archived_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class ConstructionRecord(db.Model):
    """Typed JSON payload for site operational records that share CRUD rules."""

    __tablename__ = "construction_records"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    site_id = db.Column(
        db.Integer,
        db.ForeignKey("construction_sites.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    record_type = db.Column(db.String(40), nullable=False, index=True)
    title = db.Column(db.String(180), nullable=False)
    status = db.Column(db.String(40), nullable=False, default="open", index=True)
    payload = db.Column(db.JSON, nullable=False, default=dict)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    site = db.relationship("ConstructionSite", backref=db.backref("records", cascade="all, delete-orphan"))


class ConstructionActivityState(db.Model):
    """Organization-scoped dismissal point for the overview activity feed."""

    __tablename__ = "construction_activity_states"
    __table_args__ = (
        db.UniqueConstraint("organization_id", name="uq_construction_activity_states_organization"),
    )

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cleared_at = db.Column(db.DateTime, nullable=False)
