"""
Role Scopes

Defines WHERE an employee may exercise a particular assigned role.

A Role defines WHAT an employee can do.

A RoleScope defines WHERE that role applies.

The scope belongs to an EmployeeRole assignment.

Example:

    Employee
        -> EmployeeRole
            -> Property Manager
                -> RoleScope
                    -> Property: Westlands Apartments

The same employee may therefore have:

    EmployeeRole #1
        Property Manager
        Scope: Westlands Apartments

    EmployeeRole #2
        Retail Cashier
        Scope: Nairobi Branch

scope_type and scope_id are polymorphic because different UOMS modules
own different resource tables.
"""

from datetime import datetime

from .. import db


class RoleScope(db.Model):
    __tablename__ = "role_scopes"

    id = db.Column(db.Integer, primary_key=True)

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id"),
        nullable=False,
        index=True,
    )

    # The actual employee-role assignment.
    employee_role_id = db.Column(
        db.Integer,
        db.ForeignKey("employee_roles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Module to which this scope belongs.
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("modules.id"),
        nullable=True,
        index=True,
    )

    # Type of resource being scoped.
    #
    # Examples:
    # branch
    # property
    # site
    # facility
    # project
    # warehouse
    # farm
    # campus
    scope_type = db.Column(
        db.String(50),
        nullable=False,
        index=True,
    )

    # ID of the resource.
    scope_id = db.Column(
        db.Integer,
        nullable=True,
        index=True,
    )

    starts_at = db.Column(
        db.DateTime,
        nullable=True,
    )

    expires_at = db.Column(
        db.DateTime,
        nullable=True,
        index=True,
    )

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

    # ---------------------------------------------------------
    # Relationships
    # ---------------------------------------------------------

    organization = db.relationship(
        "Organization",
        back_populates="role_scopes",
    )

    employee_role = db.relationship(
        "EmployeeRole",
        back_populates="scopes",
    )

    role = db.relationship(
        "Role",
        secondary="employee_roles",
        primaryjoin="RoleScope.employee_role_id == EmployeeRole.id",
        secondaryjoin="EmployeeRole.role_id == Role.id",
        viewonly=True,
    )

    employee = db.relationship(
        "Employee",
        secondary="employee_roles",
        primaryjoin="RoleScope.employee_role_id == EmployeeRole.id",
        secondaryjoin="EmployeeRole.employee_id == Employee.id",
        viewonly=True,
    )

    module = db.relationship(
        "Module",
        back_populates="role_scopes",
    )

    permission_overrides = db.relationship(
    "PermissionOverride",
    back_populates="role_scope",
    lazy="select",
    )
    def is_active(self):
        now = datetime.utcnow()

        if self.starts_at is not None and now < self.starts_at:
            return False

        if self.expires_at is not None and now >= self.expires_at:
            return False

        return True

    def __repr__(self):
        return (
            f"<RoleScope("
            f"id={self.id}, "
            f"employee_role_id={self.employee_role_id}, "
            f"scope_type='{self.scope_type}', "
            f"scope_id={self.scope_id}"
            f")>"
        )