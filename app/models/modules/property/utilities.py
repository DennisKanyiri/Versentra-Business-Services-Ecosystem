from datetime import datetime

from ... import db


class PropertyUtility(db.Model):
    __tablename__ = "property_utilities"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("property_units.id", ondelete="CASCADE"), nullable=True, index=True)
    utility_type = db.Column(db.String(50), nullable=False)
    meter_number = db.Column(db.String(80), nullable=False)
    previous_reading = db.Column(db.Float, nullable=False, default=0)
    current_reading = db.Column(db.Float, nullable=False, default=0)
    reading_date = db.Column(db.Date, nullable=False)
    rate = db.Column(db.Float, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    property = db.relationship("Property", back_populates="utilities")
    unit = db.relationship("PropertyUnit", back_populates="utilities")
