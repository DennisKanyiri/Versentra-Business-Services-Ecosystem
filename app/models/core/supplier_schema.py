"""Additive migration for organization-wide supplier records."""

from sqlalchemy import inspect, text

from .. import db


def migrate_supplier_schema():
    """Bring older supplier tables up to the current core model shape."""
    inspector = inspect(db.engine)
    if not inspector.has_table("suppliers"):
        return

    additions = {
        # Older deployments may have a suppliers table from an earlier schema
        # that predates module scoping. Keep this nullable for legacy records.
        "module_id": "INTEGER",
        "module_ids": "JSON NOT NULL DEFAULT '[]'",
        "organization_id": "INTEGER",
        "supplier_number": "VARCHAR(50)",
        "business_name": "VARCHAR(150)",
        "category": "VARCHAR(60) NOT NULL DEFAULT 'Other'",
        "email": "VARCHAR(120)",
        "phone": "VARCHAR(30)",
        "city": "VARCHAR(100)",
        "tax_pin": "VARCHAR(40)",
        "payment_terms": "VARCHAR(100)",
        "user_id": "INTEGER",
        "connection_id": "INTEGER",
        "contact_person": "VARCHAR(120)",
        "website": "VARCHAR(180)",
        "address": "VARCHAR(240)",
        "country": "VARCHAR(80) DEFAULT 'Kenya'",
        "credit_limit": "NUMERIC(14, 2) NOT NULL DEFAULT 0",
        "currency": "VARCHAR(8) NOT NULL DEFAULT 'KES'",
        "preferred": "BOOLEAN NOT NULL DEFAULT FALSE",
        "rating": "FLOAT NOT NULL DEFAULT 0",
        "on_time_rate": "FLOAT NOT NULL DEFAULT 0",
        "orders_count": "INTEGER NOT NULL DEFAULT 0",
        "total_spend": "NUMERIC(14, 2) NOT NULL DEFAULT 0",
        "monthly_spend": "JSON NOT NULL DEFAULT '[]'",
        "notes": "TEXT",
        "contacts": "JSON NOT NULL DEFAULT '[]'",
        "materials": "JSON NOT NULL DEFAULT '[]'",
        "stocked_materials": "JSON NOT NULL DEFAULT '[]'",
        "history": "JSON NOT NULL DEFAULT '[]'",
        "status": "VARCHAR(30) NOT NULL DEFAULT 'Active'",
        "created_at": "TIMESTAMP",
        "updated_at": "TIMESTAMP",
    }
    existing = {column["name"] for column in inspector.get_columns("suppliers")}
    with db.engine.begin() as connection:
        for name, definition in additions.items():
            if name not in existing:
                connection.execute(text(f'ALTER TABLE "suppliers" ADD COLUMN "{name}" {definition}'))
        # Preserve legacy module assignments where that column existed. The
        # introspection is deliberate: older tables may have no module_id yet.
        if "module_id" in existing or "module_id" in additions:
            if db.engine.dialect.name == "postgresql":
                connection.execute(text(
                    "UPDATE suppliers SET module_ids = json_build_array(module_id) "
                    "WHERE (module_ids IS NULL OR module_ids::text = '[]') AND module_id IS NOT NULL"
                ))
            else:
                connection.execute(text(
                    "UPDATE suppliers SET module_ids = json_array(module_id) "
                    "WHERE (module_ids IS NULL OR module_ids = '[]') AND module_id IS NOT NULL"
                ))
