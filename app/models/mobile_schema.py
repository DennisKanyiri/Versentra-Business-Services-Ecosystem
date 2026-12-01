"""Small additive migrations for independent mobile customer relationships."""

from sqlalchemy import inspect

from . import db


def migrate_mobile_schema():
    """Add nullable links without rebuilding or rewriting existing workspace tables."""
    additions = {
        "business_connections": {
            "mobile_user_id": 'INTEGER REFERENCES mobile_users(id) ON DELETE SET NULL',
        },
        "property_availability_requests": {
            "requester_mobile_user_id": 'INTEGER REFERENCES mobile_users(id) ON DELETE SET NULL',
        },
        "property_tenants": {
            "mobile_user_id": 'INTEGER REFERENCES mobile_users(id) ON DELETE SET NULL',
        },
    }
    with db.engine.begin() as connection:
        table_names = set(inspect(connection).get_table_names())
        for table_name, columns_to_add in additions.items():
            if table_name not in table_names:
                continue
            existing = {
                column["name"]
                for column in inspect(connection).get_columns(table_name)
            }
            for column_name, definition in columns_to_add.items():
                if column_name not in existing:
                    connection.exec_driver_sql(
                        f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {definition}'
                    )
            table = db.metadata.tables.get(table_name)
            if table is not None:
                for index in table.indexes:
                    if column_name in {column.name for column in index.columns}:
                        index.create(bind=connection, checkfirst=True)
