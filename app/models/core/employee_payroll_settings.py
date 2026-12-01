from datetime import datetime

from .. import db


class EmployeePayrollSettings(db.Model):
    __tablename__ = "employee_payroll_settings"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    payment_weekday = db.Column(db.Integer, nullable=False, default=2)
    working_days_per_week = db.Column(db.Integer, nullable=False, default=6)
    absent_deduction_mode = db.Column(db.String(20), nullable=False, default="none")
    absent_deduction_amount = db.Column(db.Float, nullable=False, default=0)
    daily_absent_deduction_mode = db.Column(db.String(20), nullable=False, default="none")
    daily_absent_deduction_amount = db.Column(db.Float, nullable=False, default=0)
    weekly_absent_deduction_mode = db.Column(db.String(20), nullable=False, default="none")
    weekly_absent_deduction_amount = db.Column(db.Float, nullable=False, default=0)
    hourly_absent_deduction_mode = db.Column(db.String(20), nullable=False, default="none")
    hourly_absent_deduction_amount = db.Column(db.Float, nullable=False, default=0)
    monthly_absent_deduction_mode = db.Column(db.String(20), nullable=False, default="none")
    monthly_absent_deduction_amount = db.Column(db.Float, nullable=False, default=0)
    standard_payment_amounts = db.Column(db.JSON, nullable=False, default=dict)
    late_deduction_amount = db.Column(db.Float, nullable=False, default=0)
    unmarked_day_result = db.Column(db.String(20), nullable=False, default="present")
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    organization = db.relationship("Organization")
