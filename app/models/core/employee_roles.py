"""
Employee Role Assignments

This model represents an actual assignment of a UOMS role to an employee.

Why this is a model instead of a simple many-to-many table
-----------------------------------------------------------
A simple employee_roles association table only answers:

    "Which roles does this employee have?"

UOMS needs more information:

    "Which role was assigned?"
    "When was it assigned?"
    "Who assigned it?"
    "Is it active?"
    "When does it expire?"
    "Which scopes apply to this assignment?"
    "Which permission overrides apply to this assignment?"

Therefore EmployeeRole acts as the central authorization assignment.

Authorization hierarchy
------------------------
    Employee
        -> EmployeeRole
            -> Role
                -> Permissions

            -> RoleScope(s)

            -> PermissionOverride(s)

Example
-------
An employee can be assigned:

    Property Manager
        -> Scope: Westlands Apartments

and separately:

    Retail Cashier
        -> Scope: Nairobi Branch

The employee therefore receives the permissions of both roles, but each
assignment can operate only within its permitted scope.

The organization_id is stored explicitly to support multi-tenant isolation
and simplify authorization queries.
"""


from datetime import datetime
from enum import Enum

from .. import db


class EmployeeRoleStatus(Enum):
    ACTIVE = "Active"
    INACTIVE = "Inactive"
    SUSPENDED = "Suspended"
    EXPIRED = "Expired"


class EmployeeRole(db.Model):
    __tablename__ = "employee_roles"

    id = db.Column(db.Integer, primary_key=True)

    # Organization owning this role assignment.
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id"),
        nullable=False,
        index=True,
    )

    # Employee receiving the role.
    employee_id = db.Column(
        db.Integer,
        db.ForeignKey("employees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Role being assigned.
    role_id = db.Column(
        db.Integer,
        db.ForeignKey("roles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # User who made the assignment.
    assigned_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        index=True,
    )

    # Assignment status.
    status = db.Column(
        db.Enum(EmployeeRoleStatus),
        default=EmployeeRoleStatus.ACTIVE,
        nullable=False,
    )

    # Optional validity period.
    starts_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    expires_at = db.Column(
        db.DateTime,
        nullable=True,
        index=True,
    )

    # Audit timestamps.
    created_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        nullable=False,
    )

    updated_at = db.Column(
        db.DateTime,
        default=datetime.utcnow,
        onupdate=datetime.utcnow,
        nullable=False,
    )

    __table_args__ = (
        db.UniqueConstraint(
            "organization_id",
            "employee_id",
            "role_id",
            name="uq_employee_role_assignment",
        ),
    )

    # ---------------------------------------------------------
    # Relationships
    # ---------------------------------------------------------

    organization = db.relationship(
        "Organization",
        back_populates="employee_role_assignments",
    )

    employee = db.relationship(
        "Employee",
        back_populates="role_assignments",
    )

    role = db.relationship(
        "Role",
        back_populates="employee_role_assignments",
    )

    assigned_by = db.relationship(
        "User",
        back_populates="assigned_employee_roles",
        foreign_keys=[assigned_by_id],
    )

    scopes = db.relationship(
        "RoleScope",
        back_populates="employee_role",
        cascade="all, delete-orphan",
        lazy="select",
    )

    permission_overrides = db.relationship(
        "PermissionOverride",
        back_populates="employee_role",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def is_active(self):
        """
        Determine whether this role assignment is currently active.

        A role assignment is active when:
        - its status is ACTIVE;
        - its start date has been reached, if specified;
        - its expiry date has not been reached, if specified.
        """

        if self.status != EmployeeRoleStatus.ACTIVE:
            return False

        now = datetime.utcnow()

        if self.starts_at is not None and now < self.starts_at:
            return False

        if self.expires_at is not None and now >= self.expires_at:
            return False

        return True

    def __repr__(self):
        return (
            f"<EmployeeRole("
            f"id={self.id}, "
            f"employee_id={self.employee_id}, "
            f"role_id={self.role_id}, "
            f"status='{self.status.value}'"
            f")>"
        )