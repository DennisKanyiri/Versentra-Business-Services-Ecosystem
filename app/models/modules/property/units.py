from datetime import datetime

from ... import db


UNIT_TYPES = [
    "Studio",
    "1 Bedroom",
    "2 Bedroom",
    "3 Bedroom",
    "4 Bedroom",
    "Office",
    "Shop",
    "Warehouse",
]


class PropertyUnit(db.Model):
    __tablename__ = "property_units"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = db.Column(db.Integer, db.ForeignKey("property_buildings.id", ondelete="CASCADE"), nullable=True, index=True)
    unit_number = db.Column(db.String(80), nullable=False)
    floor = db.Column(db.Integer, nullable=False, default=1)
    unit_type = db.Column(db.String(80), nullable=False)
    bedrooms = db.Column(db.Integer, nullable=False, default=0)
    bathrooms = db.Column(db.Integer, nullable=False, default=1)
    size_sqm = db.Column(db.Float)
    rent = db.Column(db.Float, nullable=False, default=0)
    deposit = db.Column(db.Float, nullable=False, default=0)
    service_charge = db.Column(db.Float, nullable=False, default=0)
    payment_frequency = db.Column(db.String(30), nullable=False, default="Monthly")
    payment_due_day = db.Column(db.Integer, nullable=False, default=5)
    status = db.Column(db.String(30), nullable=False, default="vacant", index=True)
    parking_spaces = db.Column(db.Integer, nullable=False, default=0)
    meter_electricity = db.Column(db.String(80))
    meter_water = db.Column(db.String(80))
    images = db.Column(db.JSON, nullable=False, default=list)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    property = db.relationship("Property", back_populates="units")
    building = db.relationship("PropertyBuilding", back_populates="units")
    leases = db.relationship("PropertyLease", back_populates="unit", cascade="all, delete-orphan")
    expenses = db.relationship("PropertyExpense", back_populates="unit")
    maintenance_requests = db.relationship("PropertyMaintenance", back_populates="unit")
    utilities = db.relationship("PropertyUtility", back_populates="unit")

    __table_args__ = (
        db.UniqueConstraint("property_id", "unit_number", name="uq_property_unit_number"),
    )
