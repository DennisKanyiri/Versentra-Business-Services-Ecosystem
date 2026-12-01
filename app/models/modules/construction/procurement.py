"""Construction procurement catalog and site-scoped workflow records."""

from datetime import datetime

from ... import db
from .materials import ConstructionMaterial


class ConstructionProcurementRecord(db.Model):
    """Persist a request, quotation, purchase order, or delivery with audit context.

    Quotation/order totals and line prices live in ``payload`` as operational
    source values. Finance should later consume these values without taking
    ownership of procurement decisions or duplicating the records.
    """

    __tablename__ = "construction_procurement_records"

    id = db.Column(db.Integer, primary_key=True)
    public_id = db.Column(db.String(60), nullable=False, unique=True, index=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    site_id = db.Column(db.Integer, db.ForeignKey("construction_sites.id", ondelete="CASCADE"), nullable=False, index=True)
    record_type = db.Column(db.String(24), nullable=False, index=True)
    reference = db.Column(db.String(60), nullable=False)
    status = db.Column(db.String(40), nullable=False, default="draft", index=True)
    payload = db.Column(db.JSON, nullable=False, default=dict)
    history = db.Column(db.JSON, nullable=False, default=list)
    created_by = db.Column(db.String(180), nullable=True)
    created_by_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    site = db.relationship("ConstructionSite", backref=db.backref("procurement_records", cascade="all, delete-orphan"))

    # Compatibility names used by the restored procurement routes. The JSON
    # payload remains the single source of truth for each workflow record.
    @property
    def kind(self):
        return self.record_type

    @kind.setter
    def kind(self, value):
        self.record_type = value

    @property
    def data(self):
        return self.payload

    @data.setter
    def data(self, value):
        self.payload = value


