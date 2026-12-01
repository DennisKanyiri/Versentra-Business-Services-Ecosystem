"""Organization-owned suppliers and the materials each supplier stocks."""

from datetime import datetime

from .. import db


class Supplier(db.Model):
    __tablename__ = "suppliers"
    __table_args__ = (db.UniqueConstraint("organization_id", "supplier_number", name="uq_supplier_org_number"),)

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    module_id = db.Column(db.Integer, db.ForeignKey("modules.id", ondelete="SET NULL"), nullable=True, index=True)
    # A supplier can serve several enabled business domains in one organization.
    # module_id remains the primary/legacy association for existing integrations.
    module_ids = db.Column(db.JSON, nullable=False, default=list)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    connection_id = db.Column(db.Integer, db.ForeignKey("business_connections.id", ondelete="SET NULL"), nullable=True, unique=True)
    supplier_number = db.Column(db.String(50), nullable=False)
    business_name = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(60), nullable=False, default="Other")
    contact_person = db.Column(db.String(120))
    email = db.Column(db.String(120))
    phone = db.Column(db.String(30))
    website = db.Column(db.String(180))
    address = db.Column(db.String(240))
    city = db.Column(db.String(100))
    country = db.Column(db.String(80), default="Kenya")
    tax_pin = db.Column(db.String(40))
    payment_terms = db.Column(db.String(100))
    credit_limit = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    currency = db.Column(db.String(8), nullable=False, default="KES")
    preferred = db.Column(db.Boolean, nullable=False, default=False)
    rating = db.Column(db.Float, nullable=False, default=0)
    on_time_rate = db.Column(db.Float, nullable=False, default=0)
    orders_count = db.Column(db.Integer, nullable=False, default=0)
    total_spend = db.Column(db.Numeric(14, 2), nullable=False, default=0)
    monthly_spend = db.Column(db.JSON, nullable=False, default=list)
    notes = db.Column(db.Text)
    contacts = db.Column(db.JSON, nullable=False, default=list)
    # Stocked material entries carry their supplier-specific quoted unit prices.
    materials = db.Column(db.JSON, nullable=False, default=list)
    # Earlier SQLite schemas require this legacy column. Keep it synchronized
    # with `materials`, which is the field used by the application.
    stocked_materials = db.Column(db.JSON, nullable=False, default=list)
    history = db.Column(db.JSON, nullable=False, default=list)
    status = db.Column(db.String(30), nullable=False, default="Active", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    organization = db.relationship("Organization", back_populates="suppliers")
    user = db.relationship("User", back_populates="suppliers")
    connection = db.relationship("BusinessConnection")

    @property
    def name(self):
        return self.business_name

