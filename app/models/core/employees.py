from ..core.employee_roles import EmployeeRole
from datetime import datetime
from .. import db


class Employee(db.Model):
    __tablename__ = "employees"

    id = db.Column(db.Integer, primary_key=True)

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id"),
        nullable=False,
        index=True,
    )

    # Keep this only as the employee's primary/home branch if your
    # organization uses branches.
    branch_id = db.Column(
        db.Integer,
        db.ForeignKey("branches.id"),
        nullable=True,
        index=True,
    )

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        unique=True,
        index=True,
    )

    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120))
    phone = db.Column(db.String(20))

    salary = db.Column(db.Float, default=0)

    employment_status = db.Column(
        db.String(20),
        default="Active",
    )

    automated_payment = db.Column(
        db.Boolean,
        default=False,
    )

    payment_day = db.Column(db.Integer)

    can_login = db.Column(
        db.Boolean,
        default=False,
    )

    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
    )

    # ---------------------------------------------------------
    # Relationships
    # ---------------------------------------------------------

    organization = db.relationship(
        "Organization",
        back_populates="employees",
    )

    branch = db.relationship(
        "Branch",
        back_populates="employees",
    )

    user = db.relationship(
        "User",
        back_populates="employee",
        uselist=False,
    )

    # Actual role assignments
    role_assignments = db.relationship(
        "EmployeeRole",
        back_populates="employee",
        cascade="all, delete-orphan",
        lazy="select",
    )
    profile = db.relationship(
        "EmployeeProfile",
        back_populates="employee",
        foreign_keys="EmployeeProfile.employee_id",
        cascade="all, delete-orphan",
        uselist=False,
    )
    payments = db.relationship(
        "EmployeePayment",
        back_populates="employee",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )
    attendance_records = db.relationship(
        "EmployeeAttendance",
        back_populates="employee",
        cascade="all, delete-orphan",
        passive_deletes=True,
    )

    @property
    def roles(self):
        """
        Return the active roles assigned to this employee.

        This is a convenience property for application code.
        Role assignment creation should be done through role_assignments.
        """
        return [
            assignment.role
            for assignment in self.role_assignments
            if assignment.is_active()
        ]

    def __repr__(self):
        return f"<Employee(id={self.id}, name='{self.full_name}')>"