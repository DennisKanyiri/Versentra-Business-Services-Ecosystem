from datetime import datetime

from ... import db


class PropertyMaintenance(db.Model):
    __tablename__ = "property_maintenance"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = db.Column(db.Integer, db.ForeignKey("property_buildings.id", ondelete="SET NULL"), nullable=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("property_units.id", ondelete="SET NULL"), nullable=True, index=True)
    tenant_id = db.Column(db.Integer, db.ForeignKey("property_tenants.id", ondelete="SET NULL"), nullable=True)
    issue = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(30), nullable=False, default="Medium")
    status = db.Column(db.String(30), nullable=False, default="reported", index=True)
    assigned_to = db.Column(db.String(150))
    cost = db.Column(db.Float)
    reported_date = db.Column(db.Date, nullable=False)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    property = db.relationship("Property", back_populates="maintenance_requests")
    building = db.relationship("PropertyBuilding")
    unit = db.relationship("PropertyUnit", back_populates="maintenance_requests")
    tenant = db.relationship("Tenant")