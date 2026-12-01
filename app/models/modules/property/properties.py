"""
Property Management - Property

A Property is the actual Property Management domain entity.

The Property owns property-specific information such as:
    - property type
    - address/location
    - management information
    - property description
    - buildings/blocks
    - units
    - property-specific contacts
    - property images
    - property status

A Property may have one corresponding core Branch.

The Branch acts only as the UOMS-level bridge:

    Organization
        |
        +--- Branch
               |
               +--- Property

Do not duplicate generic branch information unnecessarily.

The Property owns the actual property data.
The Branch owns only the UOMS-level reference/identity.
"""

from datetime import datetime

from ... import db


class Property(db.Model):
    __tablename__ = "properties"

    id = db.Column(db.Integer, primary_key=True,)
    # ------------------------------------------------------------------
    # UOMS ownership
    # ------------------------------------------------------------------

    organization_id = db.Column(db.Integer,db.ForeignKey("organizations.id",ondelete="CASCADE",),nullable=False,index=True,)
    # ------------------------------------------------------------------
    # Core Branch bridge
    #
    # One Property has one corresponding Branch.
    # The Branch does NOT contain property-specific information.
    # ------------------------------------------------------------------

    branch_id = db.Column(db.Integer,db.ForeignKey("branches.id", ondelete="CASCADE",), nullable=False, unique=True, index=True,)
    public_id = db.Column(db.String(50), nullable=True, unique=True, index=True)

    # ------------------------------------------------------------------
    # Property identity
    # ------------------------------------------------------------------
    property_number = db.Column(db.String(50), nullable=False, index=True,)
    name = db.Column( db.String(150), nullable=False,)

    property_type = db.Column(db.String(100), nullable=True,)

    description = db.Column(db.Text,  nullable=True,)

    # ------------------------------------------------------------------
    # Property location
    #
    # Location belongs here because it is part of the property domain.
    # ------------------------------------------------------------------

    address = db.Column(db.String(255), nullable=True,)
    latitude = db.Column(db.Float, nullable=True,)
    longitude = db.Column( db.Float, nullable=True,)

    # ------------------------------------------------------------------
    # Property contact information
    # ------------------------------------------------------------------
    phone = db.Column(db.String(30), nullable=True,)
    email = db.Column( db.String(150), nullable=True,)

    image = db.Column(db.String(500), nullable=True)
    viewing_image = db.Column(db.String(500), nullable=True)
    images = db.Column(db.JSON, nullable=False, default=list)
    archived_at = db.Column(db.DateTime, nullable=True)

    # ------------------------------------------------------------------
    # Property management
    # ------------------------------------------------------------------

    manager_employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="SET NULL",), nullable=True, index=True,)
        

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    status = db.Column(db.String(30), default="active", nullable=False, index=True,)
    is_active = db.Column(db.Boolean, default=True, nullable=False, index=True,)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False,)

    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False,)

    # ------------------------------------------------------------------
    # Relationships
    # ------------------------------------------------------------------
    organization = db.relationship("Organization", backref=db.backref("properties", lazy=True,),)
    branch = db.relationship("Branch", backref=db.backref("property", uselist=False,), foreign_keys=[branch_id],)
    manager = db.relationship("Employee", foreign_keys=[manager_employee_id], backref=db.backref("managed_properties", lazy=True,),)

    buildings = db.relationship("PropertyBuilding", back_populates="property", cascade="all, delete-orphan")
    units = db.relationship("PropertyUnit", back_populates="property", cascade="all, delete-orphan")
    expenses = db.relationship("PropertyExpense", back_populates="property", cascade="all, delete-orphan")
    maintenance_requests = db.relationship("PropertyMaintenance", back_populates="property", cascade="all, delete-orphan")
    utilities = db.relationship("PropertyUtility", back_populates="property", cascade="all, delete-orphan")

    # ------------------------------------------------------------------
    # Constraints / indexes
    # ------------------------------------------------------------------

    __table_args__ = (
        db.UniqueConstraint("organization_id", "property_number", name="uq_property_org_number",),
        db.Index("ix_property_org_status", "organization_id", "status",),
        db.Index("ix_property_org_active", "organization_id", "is_active",),)

    def __repr__(self):
        return (f"<Property("f"id={self.id}, "f"name='{self.name}', "f"organization_id={self.organization_id}"f")>")