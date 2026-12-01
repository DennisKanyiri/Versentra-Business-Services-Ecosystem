"""
Stores reusable UOMS roles.

Roles are permission bundles and can be either:

1. System roles:
   Global roles such as Owner, Administrator, Accountant, Viewer, etc.

2. Module roles:
   Roles belonging to a specific business module, such as Property Manager,
   Cashier, Project Manager, or Receptionist.

A role is not directly assigned to an employee. The EmployeeRole model
represents the actual assignment and may attach scopes and permission
overrides to that assignment.
"""

from enum import Enum

from .. import db
from ..core.role_permissions import role_permissions


class RoleStatus(Enum):
    ACTIVE = "Active"
    DISABLED = "Disabled"


class Role(db.Model):
    __tablename__ = "roles"

    id = db.Column(db.Integer, primary_key=True)

    # Stable machine-readable identifier
    # Examples:
    # owner
    # administrator
    # property.property_manager
    # retail.cashier
    code = db.Column(
        db.String(100),
        unique=True,
        nullable=False,
        index=True,
    )

    # Human-readable name
    name = db.Column(
        db.String(100),
        nullable=False,
    )

    description = db.Column(
        db.Text,
        nullable=True,
    )

    status = db.Column(
        db.Enum(RoleStatus),
        default=RoleStatus.ACTIVE,
        nullable=False,
    )

    # NULL = system/global role
    # Set = module-specific role
    module_id = db.Column(
        db.Integer,
        db.ForeignKey("modules.id"),
        nullable=True,
        index=True,
    )

    # NULL = built-in UOMS role
    # Set = organization-created custom role
    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id"),
        nullable=True,
        index=True,
    )

    # True for UOMS-provided roles.
    # False for organization-created custom roles.
    is_system = db.Column(
        db.Boolean,
        default=False,
        nullable=False,
    )

    # ---------------------------------------------------------
    # Relationships
    # ---------------------------------------------------------

    module = db.relationship(
        "Module",
        back_populates="roles",
    )

    organization = db.relationship(
        "Organization",
        back_populates="roles",
    )

    permissions = db.relationship(
        "Permission",
        secondary=role_permissions,
        back_populates="roles",
        lazy="select",
    )

    employee_role_assignments = db.relationship(
        "EmployeeRole",
        back_populates="role",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def __repr__(self):
        return (
            f"<Role("
            f"id={self.id}, "
            f"code='{self.code}', "
            f"name='{self.name}'"
            f")>"
        )