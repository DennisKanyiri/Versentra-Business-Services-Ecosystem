"""
Stores all modules available in the UOMS platform.
"""
from datetime import datetime
from enum import Enum

from .. import db

class ModuleStatus(Enum):
    ACTIVE = "Active"
    DISABLED = "Disabled"
    MAINTENANCE = "Maintenance"


class Module(db.Model):
    __tablename__ = "modules"

    id = db.Column(db.Integer, primary_key=True)

    # Basic Information
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.Text, nullable=True)

    # UI
    icon = db.Column(db.String(255), nullable=True)
    color = db.Column(db.String(20), nullable=True)

    # Status
    status = db.Column(db.Enum(ModuleStatus), default=ModuleStatus.ACTIVE, nullable=False)

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    organizations = db.relationship("OrganizationModule", back_populates="module", cascade="all, delete-orphan")
    #employees = db.relationship("Employee", back_populates = "module", cascade = "all, delete-orphan")
    branches = db.relationship("Branch", back_populates = "module", cascade = "all, delete-orphan")

    permissions = db.relationship("Permission", back_populates="module",)
    roles = db.relationship("Role", back_populates="module",)
    role_scopes = db.relationship("RoleScope", back_populates="module",)
    business_connections = db.relationship("BusinessConnection", back_populates="module", lazy="select",)
    #
    def __repr__(self):
        return f"<Module {self.name}>"