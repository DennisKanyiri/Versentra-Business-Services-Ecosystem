from datetime import datetime

from ... import db


class RetailBranchProfile(db.Model):
    __tablename__ = "retail_branch_profiles"

    id = db.Column(db.Integer, primary_key=True)
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=False, unique=True, index=True,
    )
    location = db.Column(db.String(200))
    address = db.Column(db.String(255))
    phone = db.Column(db.String(30))
    business_type = db.Column(db.String(100), nullable=False, default="General")
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    is_public = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow,
    )

    branch = db.relationship("Branch")


class RetailProduct(db.Model):
    __tablename__ = "retail_products"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    name = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(100), nullable=False, default="General")
    unit_of_measure = db.Column(db.String(30), nullable=False, default="piece")
    selling_price = db.Column(db.Float, nullable=False, default=0)
    cost_price = db.Column(db.Float, nullable=False, default=0)
    stock_quantity = db.Column(db.Float, nullable=False, default=0)
    low_stock_threshold = db.Column(db.Float, nullable=False, default=5)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow,
    )

    branch = db.relationship("Branch")
    __table_args__ = (
        db.UniqueConstraint("id", "branch_id", "organization_id", name="uq_retail_product_tenant"),
        db.CheckConstraint("selling_price >= 0", name="ck_retail_product_selling_price"),
        db.CheckConstraint("cost_price >= 0", name="ck_retail_product_cost_price"),
        db.CheckConstraint("stock_quantity >= 0", name="ck_retail_product_stock"),
        db.CheckConstraint("low_stock_threshold >= 0", name="ck_retail_product_low_stock"),
        db.Index("ix_retail_product_branch_active_name", "branch_id", "is_active", "name"),
    )


class RetailSale(db.Model):
    __tablename__ = "retail_sales"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    reference = db.Column(db.String(40), nullable=False)
    total_amount = db.Column(db.Float, nullable=False, default=0)
    payment_method = db.Column(db.String(30), nullable=False)
    cashier_employee_id = db.Column(db.Integer, db.ForeignKey("employees.id", ondelete="SET NULL"))
    customer_id = db.Column(db.Integer, db.ForeignKey("retail_customers.id", ondelete="SET NULL"))
    timestamp = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    branch = db.relationship("Branch")
    cashier = db.relationship("Employee")
    customer = db.relationship("RetailCustomer")
    items = db.relationship(
        "RetailSaleItem", back_populates="sale", cascade="all, delete-orphan",
        order_by="RetailSaleItem.id",
    )
    __table_args__ = (
        db.UniqueConstraint("id", "branch_id", "organization_id", name="uq_retail_sale_tenant"),
        db.UniqueConstraint("organization_id", "branch_id", "reference", name="uq_retail_sale_reference"),
        db.CheckConstraint("total_amount >= 0", name="ck_retail_sale_total"),
        db.Index("ix_retail_sale_branch_timestamp", "branch_id", "timestamp"),
    )


class RetailSaleItem(db.Model):
    __tablename__ = "retail_sale_items"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    sale_id = db.Column(db.Integer, nullable=False)
    product_id = db.Column(db.Integer, nullable=False)
    product_name = db.Column(db.String(150), nullable=False)
    quantity = db.Column(db.Float, nullable=False)
    unit_price = db.Column(db.Float, nullable=False)
    total = db.Column(db.Float, nullable=False)

    sale = db.relationship("RetailSale", back_populates="items")
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["sale_id", "branch_id", "organization_id"],
            ["retail_sales.id", "retail_sales.branch_id", "retail_sales.organization_id"],
            ondelete="CASCADE",
        ),
        db.ForeignKeyConstraint(
            ["product_id", "branch_id", "organization_id"],
            ["retail_products.id", "retail_products.branch_id", "retail_products.organization_id"],
            ondelete="RESTRICT",
        ),
        db.CheckConstraint("quantity > 0", name="ck_retail_sale_item_quantity"),
        db.CheckConstraint("unit_price >= 0 AND total >= 0", name="ck_retail_sale_item_amounts"),
        db.Index("ix_retail_sale_item_sale", "sale_id"),
    )


class RetailStockMovement(db.Model):
    __tablename__ = "retail_stock_movements"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    product_id = db.Column(db.Integer, nullable=False)
    movement_type = db.Column(db.String(30), nullable=False)
    quantity_change = db.Column(db.Float, nullable=False)
    note = db.Column(db.String(255))
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    __table_args__ = (
        db.ForeignKeyConstraint(
            ["product_id", "branch_id", "organization_id"],
            ["retail_products.id", "retail_products.branch_id", "retail_products.organization_id"],
            ondelete="CASCADE",
        ),
        db.CheckConstraint("quantity_change != 0", name="ck_retail_stock_movement_change"),
        db.Index("ix_retail_stock_branch_created", "branch_id", "created_at"),
    )


class RetailCustomerBranch(db.Model):
    __tablename__ = "retail_customer_branches"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    customer_id = db.Column(
        db.Integer, db.ForeignKey("retail_customers.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        db.UniqueConstraint("branch_id", "customer_id", name="uq_retail_customer_branch"),
        db.Index("ix_retail_customer_branch_org", "organization_id", "branch_id"),
    )


class RetailActivity(db.Model):
    __tablename__ = "retail_activity"

    id = db.Column(db.Integer, primary_key=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    branch_id = db.Column(
        db.Integer, db.ForeignKey("branches.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    message = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)

    __table_args__ = (
        db.Index("ix_retail_activity_branch_created", "branch_id", "created_at"),
    )
