from datetime import date, datetime

from .. import db


class EmployeeProfile(db.Model):
    """Employment and compensation details, separate from UOMS authorization."""

    __tablename__ = "employee_profiles"

    id = db.Column(db.Integer, primary_key=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    module_id = db.Column(db.Integer, db.ForeignKey("modules.id"), nullable=True, index=True)
    branch_id = db.Column(db.Integer, db.ForeignKey("branches.id", ondelete="SET NULL"), nullable=True, index=True)
    identifier = db.Column(db.String(80), nullable=False)
    organization_role_label = db.Column(db.String(100), nullable=False, default="Employee")
    domain_role_label = db.Column(db.String(100), nullable=False, default="Employee")
    employment_type = db.Column(db.String(50), nullable=False, default="Permanent")
    reports_to_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="SET NULL"), nullable=True)
    start_date = db.Column(db.Date, nullable=False, default=date.today)
    end_date = db.Column(db.Date)
    payment_basis = db.Column(db.String(50))
    payment_amount = db.Column(db.Float, nullable=False, default=0)
    contract_credit_balance = db.Column(db.Float, nullable=False, default=0)
    payroll_credit_balance = db.Column(db.Float, nullable=False, default=0)
    payment_frequency = db.Column(db.String(30))
    payment_method = db.Column(db.String(30))
    payment_day = db.Column(db.Integer)
    payment_account = db.Column(db.String(150))
    payment_notes = db.Column(db.Text)
    status = db.Column(db.String(20), nullable=False, default="active", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee = db.relationship("Employee", foreign_keys=[employee_id], back_populates="profile")
    reports_to = db.relationship("Employee", foreign_keys=[reports_to_id])
    module = db.relationship("Module")
    branch = db.relationship("Branch")
