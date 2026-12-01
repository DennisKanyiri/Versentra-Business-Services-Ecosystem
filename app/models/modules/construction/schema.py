from sqlalchemy import inspect, text

from ... import db


def migrate_construction_schema():
    """Add site setup and material quantity fields to existing construction databases."""
    inspector = inspect(db.engine)
    with db.engine.begin() as connection:
        if inspector.has_table("construction_sites"):
            site_columns = {column["name"] for column in inspector.get_columns("construction_sites")}
            if "foreman_employee_id" not in site_columns:
                connection.execute(text('ALTER TABLE "construction_sites" ADD COLUMN "foreman_employee_id" INTEGER'))
            if "is_configured" not in site_columns:
                connection.execute(text('ALTER TABLE "construction_sites" ADD COLUMN "is_configured" BOOLEAN NOT NULL DEFAULT FALSE'))
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_construction_sites_foreman_employee_id ON construction_sites (foreman_employee_id)"))
            connection.execute(text("CREATE INDEX IF NOT EXISTS ix_construction_sites_is_configured ON construction_sites (is_configured)"))

        if inspector.has_table("construction_materials"):
            material_columns = {column["name"] for column in inspector.get_columns("construction_materials")}
            if "default_quantity" not in material_columns:
                connection.execute(text('ALTER TABLE "construction_materials" ADD COLUMN "default_quantity" FLOAT'))
            if "stock_on_hand" not in material_columns:
                connection.execute(text('ALTER TABLE "construction_materials" ADD COLUMN "stock_on_hand" FLOAT'))
            if "reorder_level" not in material_columns:
                connection.execute(text('ALTER TABLE "construction_materials" ADD COLUMN "reorder_level" FLOAT'))

        if inspector.has_table("construction_procurement_records"):
            record_columns = {column["name"] for column in inspector.get_columns("construction_procurement_records")}
            if "history" not in record_columns:
                connection.execute(text('ALTER TABLE "construction_procurement_records" ADD COLUMN "history" JSON NOT NULL DEFAULT \'[]\''))
            if "created_by" not in record_columns:
                connection.execute(text('ALTER TABLE "construction_procurement_records" ADD COLUMN "created_by" VARCHAR(180)'))
