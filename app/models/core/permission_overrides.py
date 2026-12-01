"""
Permission Overrides

This model stores employee-specific permission exceptions that modify the
permissions inherited from the employee's assigned roles.

Purpose
-------
UOMS permissions normally come from:

    Employee -> Role -> Permission

A PermissionOverride allows an organization administrator to make an
employee-specific exception without creating another role.

Examples
--------
1. Grant a permission that the employee's role does not normally have:

    Property Manager
        + reports.export

2. Deny a permission that the employee's role normally has:

    Property Manager
        - property.rent.refund

3. Apply the exception only within a particular scope:

    Employee
        -> Property Manager
        -> Deny property.rent.refund
        -> Scope: Westlands Apartments

The effect field determines whether the override grants or denies the
permission.

Recommended precedence when calculating effective permissions
--------------------------------------------------------------
1. Scope-specific DENY
2. Scope-specific GRANT
3. Global DENY
4. Global GRANT
5. Role-derived permission

An explicit DENY should therefore be stronger than a GRANT inherited from
a role.

This model does not replace roles. It provides controlled exceptions to
role-based permissions.
"""

from datetime import datetime
from enum import Enum

from .. import db


class PermissionOverrideEffect(Enum):
    GRANT = "grant"
    DENY = "deny"


class PermissionOverride(db.Model):
    __tablename__ = "permission_overrides"

    id = db.Column(db.Integer, primary_key=True)

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id"),
        nullable=False,
        index=True,
    )

    # The employee-role assignment being modified.
    employee_role_id = db.Column(
        db.Integer,
        db.ForeignKey("employee_roles.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    permission_id = db.Column(
        db.Integer,
        db.ForeignKey("permissions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Optional: restrict this override to one RoleScope.
    role_scope_id = db.Column(
        db.Integer,
        db.ForeignKey("role_scopes.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )

    effect = db.Column(
        db.Enum(PermissionOverrideEffect),
        nullable=False,
    )

    reason = db.Column(
        db.Text,
        nullable=True,
    )

    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id"),
        nullable=True,
        index=True,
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
        back_populates="permission_overrides",
    )

    employee_role = db.relationship(
        "EmployeeRole",
        back_populates="permission_overrides",
    )

    permission = db.relationship(
        "Permission",
        back_populates="permission_overrides",
    )

    role_scope = db.relationship(
        "RoleScope",
        back_populates="permission_overrides",
    )

    created_by = db.relationship(
        "User",
        back_populates="created_permission_overrides",
        foreign_keys=[created_by_id],
    )

    def is_active(self):
        if self.expires_at is None:
            return True

        return datetime.utcnow() < self.expires_at

    def __repr__(self):
        return (
            f"<PermissionOverride("
            f"id={self.id}, "
            f"employee_role_id={self.employee_role_id}, "
            f"permission_id={self.permission_id}, "
            f"effect='{self.effect.value}'"
            f")>"
        )