"""Small additive migrations for the provider integration tables."""

from sqlalchemy import inspect, text

from .. import db


def migrate_integrations_schema():
    inspector = inspect(db.engine)
    if not inspector.has_table("stk_push_attempts"):
        return
    existing = {column["name"] for column in inspector.get_columns("stk_push_attempts")}
    additions = {
        "property_id": "INTEGER",
        "lease_id": "INTEGER",
        "period": "VARCHAR(40)",
        "credentials_snapshot": "TEXT",
        "customer_type": "VARCHAR(20)",
        "attempt_kind": "VARCHAR(30) NOT NULL DEFAULT 'property_rent'",
        "organization_id": "INTEGER",
        "workspace_owner_id": "INTEGER",
        "request_id": "VARCHAR(80)",
        "request_fingerprint": "VARCHAR(64)",
        "checkout_selection": "JSON",
    }
    with db.engine.begin() as connection:
        for column_name, definition in additions.items():
            if column_name not in existing:
                connection.execute(text(
                    f'ALTER TABLE "stk_push_attempts" ADD COLUMN "{column_name}" {definition}'
                ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_stk_push_attempts_property_id "
            "ON stk_push_attempts (property_id)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_stk_push_attempts_lease_id "
            "ON stk_push_attempts (lease_id)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_stk_push_attempts_period "
            "ON stk_push_attempts (period)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_stk_push_attempts_attempt_kind "
            "ON stk_push_attempts (attempt_kind)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_stk_push_attempts_organization_id "
            "ON stk_push_attempts (organization_id)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_stk_push_attempts_workspace_owner_id "
            "ON stk_push_attempts (workspace_owner_id)"
        ))
        connection.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_stk_push_attempts_request_id "
            "ON stk_push_attempts (request_id)"
        ))
