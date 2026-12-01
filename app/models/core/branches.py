"""
UOMS Core Branch

A Branch is a lightweight UOMS-level bridge between an Organization,
a Module, and a module-specific business entity.

It is NOT the module's domain model.

Examples:
    Organization
        ├── Property Management
        │      ├── Branch -> Property
        │      ├── Branch -> Property
        │      └── Branch -> Property
        │
        ├── Retail
        │      ├── Branch -> Store
        │      └── Branch -> Store
        │
        └── Agriculture
               ├── Branch -> Farm
               └── Branch -> Farm

The module-specific model owns all domain-specific information.

Branch exists primarily to provide a common UOMS-level reference for:
    - organization
    - module
    - module entity
    - branch identity/code
    - activation/status
    - common audit information

Do NOT place module-specific fields such as:
    - property address
    - property type
    - number of units
    - rent
    - property manager
    - crop type
    - livestock information
    - store inventory

in this model.
"""

from datetime import datetime

from .. import db


class Branch(db.Model):
    __tablename__ = "branches"

    id = db.Column(
        db.Integer,
        primary_key=True,
    )

    # ------------------------------------------------------------------
    # UOMS ownership
    # ------------------------------------------------------------------

    organization_id = db.Column(
        db.Integer,
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    module_id = db.Column(
        db.Integer,
        db.ForeignKey("modules.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # ------------------------------------------------------------------
    # Generic branch identity
    #
    # These fields are deliberately generic enough to work across
    # Property, Retail, Agriculture, Construction, etc.
    # ------------------------------------------------------------------

    name = db.Column(
        db.String(150),
        nullable=False,
    )

    code = db.Column(
        db.String(50),
        nullable=True,
    )

    description = db.Column(
        db.Text,
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Generic lifecycle
    # ------------------------------------------------------------------

    is_active = db.Column(
        db.Boolean,
        default=True,
        nullable=False,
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

    # ------------------------------------------------------------------
    # Relationships
    # ------------------------------------------------------------------

    organization = db.relationship(
        "Organization",
        backref=db.backref(
            "branches",
            lazy=True,
        ),
    )

    module = db.relationship(
        "Module",
        back_populates="branches",
    )

    employees = db.relationship(
    "Employee",
    back_populates="branch",
)

    # ------------------------------------------------------------------
    # Constraints / indexes
    # ------------------------------------------------------------------

    __table_args__ = (
        db.UniqueConstraint(
            "organization_id",
            "module_id",
            "code",
            name="uq_branch_org_module_code",
        ),
        db.Index(
            "ix_branch_org_module_active",
            "organization_id",
            "module_id",
            "is_active",
        ),
    )

    def __repr__(self):
        return (
            f"<Branch("
            f"id={self.id}, "
            f"name='{self.name}', "
            f"organization_id={self.organization_id}, "
            f"module_id={self.module_id}"
            f")>"
        )