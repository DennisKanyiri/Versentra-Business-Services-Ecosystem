"""Append-only material and equipment movements for site accountability."""

from datetime import datetime

from ... import db


class ConstructionResourceTransaction(db.Model):
    """A persisted movement or use of an existing construction resource."""

    __tablename__ = "construction_resource_transactions"
    __table_args__ = (
        db.UniqueConstraint(
            "organization_id", "source_type", "source_id", "resource_id",
            name="uq_con_resource_source_line",
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(60), nullable=False, unique=True, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    site_id = db.Column(db.Integer, db.ForeignKey("construction_sites.id", ondelete="CASCADE"), nullable=False, index=True)
    material_id = db.Column(db.Integer, db.ForeignKey("construction_materials.id", ondelete="RESTRICT"), nullable=True, index=True)
    resource_type = db.Column(db.String(24), nullable=False, default="material", index=True)
    resource_id = db.Column(db.String(60), nullable=True, index=True)
    transaction_type = db.Column(db.String(24), nullable=False, index=True)
    quantity = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(30), nullable=False)
    activity_id = db.Column(db.String(60), nullable=True, index=True)
    recipient = db.Column(db.String(160), nullable=True)
    request_id = db.Column(db.String(60), nullable=True, index=True)
    issue_id = db.Column(db.String(60), nullable=True, index=True)
    source_type = db.Column(db.String(40), nullable=True)
    source_id = db.Column(db.String(100), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    site = db.relationship("ConstructionSite")
    material = db.relationship("ConstructionMaterial")
    created_by = db.relationship("User")
