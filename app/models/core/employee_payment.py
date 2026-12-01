from datetime import datetime

from .. import db


class EmployeePayment(db.Model):
    __tablename__ = "employee_payments"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    period_start = db.Column(db.Date, nullable=False)
    period_end = db.Column(db.Date, nullable=False)
    period_label = db.Column(db.String(120), nullable=False)
    gross_amount = db.Column(db.Float, nullable=False)
    attendance_adjustment = db.Column(db.Float, nullable=False, default=0)
    deductions = db.Column(db.JSON, nullable=False, default=list)
    deductions_total = db.Column(db.Float, nullable=False, default=0)
    net_amount = db.Column(db.Float, nullable=False)
    payment_type = db.Column(db.String(20), nullable=False, default="salary")
    period_deduction_amount = db.Column(db.Float, nullable=False, default=0)
    note = db.Column(db.String(255))
    payment_method = db.Column(db.String(30))
    payment_group_id = db.Column(db.Integer, db.ForeignKey("employee_payment_groups.id", ondelete="SET NULL"), nullable=True, index=True)
    request_id = db.Column(db.String(80), nullable=True)
    contract_allocations = db.Column(db.JSON, nullable=False, default=list)
    payroll_credit_applied = db.Column(db.Float, nullable=False, default=0)
    overdraft_amount = db.Column(db.Float, nullable=False, default=0)
    overdraft_action = db.Column(db.String(20))
    status = db.Column(db.String(20), nullable=False, default="paid")
    paid_on = db.Column(db.Date, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        db.Index(
            "uq_employee_payment_request",
            "organization_id",
            "employee_id",
            "request_id",
            unique=True,
        ),
    )

    employee = db.relationship("Employee", back_populates="payments")
    payment_group = db.relationship("EmployeePaymentGroup", back_populates="payments")


class EmployeePaymentGroup(db.Model):
    __tablename__ = "employee_payment_groups"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    coordinator_employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="SET NULL"))
    period_start = db.Column(db.Date, nullable=False)
    period_end = db.Column(db.Date, nullable=False)
    total_amount = db.Column(db.Float, nullable=False)
    payment_method = db.Column(db.String(30), nullable=False, default="Cash")
    cash_note_value = db.Column(db.Integer)
    notes = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    payments = db.relationship("EmployeePayment", back_populates="payment_group")
