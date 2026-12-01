from datetime import datetime

from .. import db


class EmployeeAttendance(db.Model):
    __tablename__ = "employee_attendance"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="CASCADE"), nullable=False, index=True)
    attendance_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), nullable=False)
    hours_worked = db.Column(db.Float, nullable=False, default=0)
    note = db.Column(db.String(255))
    marked_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    employee = db.relationship("Employee", back_populates="attendance_records")

    __table_args__ = (
        db.UniqueConstraint("employee_id", "attendance_date", name="uq_employee_attendance_date"),
    )
