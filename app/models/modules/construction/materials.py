"""Suggested construction materials shown in the procurement catalog.

These are suggestions only. Organizations create their own material records
when selecting an item, so this list never seeds or implies company stock.
"""

from datetime import datetime

from ... import db


class ConstructionMaterial(db.Model):
    """Organization-owned construction catalog; stock policy belongs to Resources."""

    __tablename__ = "construction_materials"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(50), nullable=False, unique=True, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True)
    name = db.Column(db.String(160), nullable=False)
    category = db.Column(db.String(80), nullable=False, index=True)
    unit = db.Column(db.String(30), nullable=False)
    item_type = db.Column(db.String(20), nullable=False, default="material")
    activity_tags = db.Column(db.JSON, nullable=False, default=list)
    structural_systems = db.Column(db.JSON, nullable=False, default=list)
    default_quantity = db.Column(db.Float, nullable=True)
    stock_on_hand = db.Column(db.Float, nullable=True)
    reorder_level = db.Column(db.Float, nullable=True)
    active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

SUGGESTED_MATERIALS = (
    {"name": "Cement", "category": "Structural", "unit": "bag"},
    {"name": "River sand", "category": "Structural", "unit": "m³"},
    {"name": "Ballast / aggregate", "category": "Structural", "unit": "m³"},
    {"name": "Building stones", "category": "Masonry", "unit": "piece"},
    {"name": "Concrete blocks", "category": "Masonry", "unit": "piece"},
    {"name": "Reinforcement bars", "category": "Structural", "unit": "length"},
    {"name": "Binding wire", "category": "Structural", "unit": "kg"},
    {"name": "Formwork timber", "category": "Structural", "unit": "length"},
    {"name": "Hardcore", "category": "Foundation", "unit": "m³"},
    {"name": "Damp-proof membrane", "category": "Foundation", "unit": "roll"},
    {"name": "Floor tiles", "category": "Flooring", "unit": "m²"},
    {"name": "Tile adhesive", "category": "Flooring", "unit": "bag"},
    {"name": "Grout", "category": "Flooring", "unit": "bag"},
    {"name": "Roofing sheets", "category": "Roofing", "unit": "piece"},
    {"name": "Roofing timber", "category": "Roofing", "unit": "length"},
    {"name": "Electrical cable", "category": "Electrical", "unit": "m"},
    {"name": "Conduit", "category": "Electrical", "unit": "m"},
    {"name": "Switches and sockets", "category": "Electrical", "unit": "piece"},
    {"name": "Plumbing pipe", "category": "Plumbing", "unit": "length"},
    {"name": "Pipe fittings and valves", "category": "Plumbing", "unit": "piece"},
    {"name": "Water tank", "category": "Plumbing", "unit": "piece"},
    {"name": "Paint and primer", "category": "Finishes", "unit": "litre"},
    {"name": "Doors", "category": "Finishes", "unit": "piece"},
    {"name": "Windows", "category": "Finishes", "unit": "piece"},
    {"name": "Scaffolding hire", "category": "Equipment", "unit": "day"},
)
