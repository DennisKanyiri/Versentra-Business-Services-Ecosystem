"""keeps track of the registered users and their related data"""
from .. import db
from datetime import datetime
from enum import Enum


class AccountStatus(Enum):
    ACTIVE = "Active"
    PENDING = "Pending"
    SUSPENDED = "Suspended"
    LOCKED = "Locked"
    DEACTIVATED = "Deactivated"


class User(db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)

    # Personal Information
    name = db.Column(db.String(50), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(20), unique=True, nullable=True)
    profile_photo = db.Column(db.String(255), nullable=True)
    
    # Authentication
    password_hash = db.Column(db.String(255), nullable=False)
    email_verified = db.Column(db.Boolean, default=False, nullable=False)
    phone_verified = db.Column(db.Boolean, default=False, nullable=False)
    two_factor_enabled = db.Column(db.Boolean, default=False, nullable=False)
    # Security
    account_status = db.Column(db.Enum(AccountStatus), default=AccountStatus.PENDING, nullable=False)
    last_login = db.Column(db.DateTime, nullable=True)

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id"), nullable=False)
    organization = db.relationship("Organization", back_populates="users")

    assigned_employee_roles = db.relationship("EmployeeRole", back_populates="assigned_by", foreign_keys="EmployeeRole.assigned_by_id",)

    employee = db.relationship("Employee", back_populates="user", uselist=False)
    created_permission_overrides = db.relationship("PermissionOverride", back_populates="created_by", foreign_keys="PermissionOverride.created_by_id",)

    business_connections = db.relationship("BusinessConnection", back_populates="user", cascade="all, delete-orphan", lazy="select",)
    property_tenants = db.relationship("Tenant",  back_populates="user",)
    retail_customers = db.relationship("RetailCustomer", back_populates="user",)
    suppliers = db.relationship("Supplier", back_populates="user")
    #notifications = db.relationship("Notification", back_populates="user", cascade="all, delete-orphan")
    #activity_logs = db.relationship("ActivityLog", back_populates="user", cascade="all, delete-orphan")
    #audit_logs = db.relationship("AuditLog", back_populates="user", cascade="all, delete-orphan")
    #sessions = db.relationship("UserSession", back_populates="user", cascade="all, delete-orphan")
    #api_tokens = db.relationship("APIToken", back_populates="user", cascade="all, delete-orphan")

    def __repr__(self):
        return (
            f"<User(id={self.id}, "
            f"email='{self.email}', "
            f"status='{self.account_status.value}')>"
        )
