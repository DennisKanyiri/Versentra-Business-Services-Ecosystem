from sqlalchemy import inspect, text

from ... import db


def migrate_property_schema():
    """Add property fields that create_all cannot add to an existing SQLite DB."""
    inspector = inspect(db.engine)
    additions = {
        "properties": {
            "public_id": "VARCHAR(50)",
            "image": "VARCHAR(500)",
            "viewing_image": "VARCHAR(500)",
            "images": "JSON NOT NULL DEFAULT '[]'",
            "archived_at": "TIMESTAMP",
        },
        "property_tenants": {
            "public_id": "VARCHAR(50)",
            "unit_reference": "VARCHAR(255)",
            "invitation_code": "VARCHAR(100)",
            "id_number": "VARCHAR(80)",
            "emergency_contact": "VARCHAR(255)",
            "employer": "VARCHAR(150)",
            "archived_at": "TIMESTAMP",
        },
        "property_leases": {
            "occupant_count": "INTEGER NOT NULL DEFAULT 1",
        },
        "property_rent_payments": {
            "late_fee_amount": "FLOAT NOT NULL DEFAULT 0",
            "late_fee_waived": "BOOLEAN NOT NULL DEFAULT FALSE",
        },
        "property_expenses": {
            # Keep existing records' historical behavior (full amount per
            # affected lease) when this feature is added to an existing DB.
            "allocation_basis": "VARCHAR(20) NOT NULL DEFAULT 'per_lease'",
            "lease_charge_amount": "FLOAT",
        },
    }

    with db.engine.begin() as connection:
        for table_name, columns in additions.items():
            if not inspector.has_table(table_name):
                continue
            existing = {column["name"] for column in inspector.get_columns(table_name)}
            for column_name, definition in columns.items():
                if column_name not in existing:
                    connection.execute(text(
                        f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {definition}'
                    ))

        if inspector.has_table("properties"):
            connection.execute(text(
                "UPDATE properties SET public_id = 'prop-' || CAST(id AS VARCHAR) "
                "WHERE public_id IS NULL OR public_id = ''"
            ))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "uq_properties_public_id_migration ON properties (public_id)"
            ))
        if inspector.has_table("property_tenants"):
            connection.execute(text(
                "UPDATE property_tenants SET public_id = 'tenant-' || CAST(id AS VARCHAR) "
                "WHERE public_id IS NULL OR public_id = ''"
            ))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "uq_property_tenants_public_id_migration ON property_tenants (public_id)"
            ))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "uq_property_tenants_invitation_code_migration "
                "ON property_tenants (invitation_code)"
            ))
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS "
                "uq_property_tenant_org_number_migration "
                "ON property_tenants (organization_id, tenant_number)"
            ))
