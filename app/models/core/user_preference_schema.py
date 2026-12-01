from sqlalchemy import inspect, text

from .. import db


def migrate_user_preferences_schema():
    inspector = inspect(db.engine)
    if not inspector.has_table("user_preferences"):
        return

    columns = {column["name"] for column in inspector.get_columns("user_preferences")}
    if "dashboard_view" in columns:
        return

    with db.engine.begin() as connection:
        connection.execute(text(
            'ALTER TABLE "user_preferences" '
            'ADD COLUMN "dashboard_view" VARCHAR(20)'
        ))
