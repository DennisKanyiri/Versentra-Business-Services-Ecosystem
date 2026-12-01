from datetime import datetime

from ... import db


class PropertyExpense(db.Model):
    __tablename__ = "property_expenses"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    property_id = db.Column(db.Integer, db.ForeignKey("properties.id", ondelete="CASCADE"), nullable=False, index=True)
    building_id = db.Column(db.Integer, db.ForeignKey("property_buildings.id", ondelete="SET NULL"), nullable=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("property_units.id", ondelete="SET NULL"), nullable=True, index=True)
    category = db.Column(db.String(80), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    expense_date = db.Column(db.Date, nullable=False)
    supplier = db.Column(db.String(150))
    payment_method = db.Column(db.String(40))
    recurring = db.Column(db.Boolean, nullable=False, default=False)
    frequency = db.Column(db.String(30), nullable=False, default="One-time")
    notes = db.Column(db.Text)
    allocation_mode = db.Column(db.String(20), nullable=False, default="none")
    unit_ids = db.Column(db.JSON, nullable=False, default=list)
    # amount remains the actual recorded expense cost. These fields control
    # how that cost is recovered through affected tenant rent charges.
    allocation_basis = db.Column(db.String(20), nullable=False, default="per_lease")
    lease_charge_amount = db.Column(db.Float)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    property = db.relationship("Property", back_populates="expenses")
    building = db.relationship("PropertyBuilding")
    unit = db.relationship("PropertyUnit", back_populates="expenses")
