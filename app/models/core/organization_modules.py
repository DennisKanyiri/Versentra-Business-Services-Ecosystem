"""
Connects organizations with the UOMS modules they have activated.
"""

from datetime import datetime
from .. import db
from enum import Enum

class ModuleConfigurationStatus(Enum):
    NOT_CONFIGURED = "Not Configured"
    CONFIGURED = "Configured"

class ModuleSubscriptionStatus(Enum):
    ACTIVE = "Active"
    SUSPENDED = "Suspended"
    EXPIRED = "Expired"
    TRIAL = "Trial"


class OrganizationModule(db.Model):
    __tablename__ = "organization_modules"
    id = db.Column(db.Integer, primary_key=True)

    # Foreign Keys
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id"), nullable=False)
    module_id = db.Column(db.Integer, db.ForeignKey("modules.id"), nullable=False)

    # Subscription Information
    status = db.Column(db.Enum(ModuleSubscriptionStatus), default=ModuleSubscriptionStatus.TRIAL, nullable=False)
    configuration_status = db.Column(db.Enum(ModuleConfigurationStatus), default=ModuleConfigurationStatus.NOT_CONFIGURED, nullable=False)
    activated_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    expires_at = db.Column(db.DateTime, nullable=True)

    # Module-specific settings. The unified organization-wide billing snapshot
    # is stored separately in workspace_subscriptions.
    settings = db.Column(db.JSON, nullable=True)

    # Audit
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    # Relationships
    organization = db.relationship("Organization", back_populates="modules")
    module = db.relationship("Module", back_populates="organizations")

    def __repr__(self):
        return (f"<OrganizationModule("f"organization_id={self.organization_id}, "f"module={self.module.name})>")