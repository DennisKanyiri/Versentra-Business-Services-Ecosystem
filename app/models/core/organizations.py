"""
Stores organizations/businesses registered on UOMS.

An Organization is the top-level tenant/business boundary in UOMS.
It owns users, employees, enabled modules, roles, role assignments,
permission overrides, role scopes, and business/customer connections.

Module-specific business entities such as tenants, retail customers, and
construction suppliers may also belong to an organization. These
relationships provide convenient organization-level access to those records;
the actual domain models remain inside their respective modules.
"""

from datetime import datetime
from enum import Enum

from .. import db

BUSINESS_TYPES = (
    "Individual",
    "Sole Proprietorship",
    "Partnership",
    "Limited Company",
)


class ManagementScope(Enum):
    SINGLE_DOMAIN = "single_domain"
    MULTI_DOMAIN = "multi_domain"


class OrganizationStatus(Enum):
    ACTIVE = "Active"
    PENDING = "Pending"
    SUSPENDED = "Suspended"
    CLOSED = "Closed"


class Organization(db.Model):
    __tablename__ = "organizations"

    id = db.Column(db.Integer, primary_key=True)

    # ------------------------------------------------------------------
    # Basic Information
    # ------------------------------------------------------------------

    name = db.Column(
        db.String(150),
        nullable=False,
    )

    business_type = db.Column(
        db.String(100),
        nullable=False,
    )

    registration_number = db.Column(
        db.String(100),
        unique=True,
        nullable=True,
    )

    management_scope = db.Column(
        db.Enum(ManagementScope),
        nullable=False,
        default=ManagementScope.SINGLE_DOMAIN,
        index=True,
    )

    tax_number = db.Column(
        db.String(100),
        unique=True,
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Contact Information
    # ------------------------------------------------------------------

    website = db.Column(
        db.String(255),
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Address
    # ------------------------------------------------------------------

    country = db.Column(
        db.String(100),
        nullable=True,
    )

    county = db.Column(
        db.String(100),
        nullable=True,
    )

    city = db.Column(
        db.String(100),
        nullable=True,
    )

    postal_address = db.Column(
        db.String(255),
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Branding
    # ------------------------------------------------------------------

    logo = db.Column(
        db.String(255),
        nullable=True,
    )

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    status = db.Column(
        db.Enum(OrganizationStatus),
        default=OrganizationStatus.ACTIVE,
        nullable=False,
    )

    # ------------------------------------------------------------------
    # Audit
    # ------------------------------------------------------------------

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
    # Core Relationships
    # ------------------------------------------------------------------

    users = db.relationship(
        "User",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    modules = db.relationship(
        "OrganizationModule",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    employees = db.relationship(
        "Employee",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    # ------------------------------------------------------------------
    # Authorization
    # ------------------------------------------------------------------

    roles = db.relationship(
        "Role",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    employee_role_assignments = db.relationship(
        "EmployeeRole",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    permission_overrides = db.relationship(
        "PermissionOverride",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    role_scopes = db.relationship(
        "RoleScope",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    # ------------------------------------------------------------------
    # Business Connections
    # ------------------------------------------------------------------

    business_connections = db.relationship(
        "BusinessConnection",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    # ------------------------------------------------------------------
    # Module-Specific Business Relationships
    # ------------------------------------------------------------------

    property_tenants = db.relationship(
        "Tenant",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    retail_customers = db.relationship(
        "RetailCustomer",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    suppliers = db.relationship(
        "Supplier",
        back_populates="organization",
        cascade="all, delete-orphan",
    )

    def __repr__(self):
        return f"<Organization(id={self.id}, name='{self.name}')>"
