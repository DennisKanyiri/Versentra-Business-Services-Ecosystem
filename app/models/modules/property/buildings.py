from datetime import datetime

from ... import db


class PropertyBuilding(db.Model):
    __tablename__ = "property_buildings"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False)
    floors = db.Column(db.Integer, nullable=False, default=1)
    status = db.Column(db.String(30), nullable=False, default="active")
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    property = db.relationship("Property", back_populates="buildings")
    units = db.relationship("PropertyUnit", back_populates="building", cascade="all, delete-orphan")

    __table_args__ = (
        db.UniqueConstraint("property_id", "name", name="uq_property_building_name"),
    )