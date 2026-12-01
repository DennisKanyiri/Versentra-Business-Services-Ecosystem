from sqlalchemy import inspect, text

from .. import db


def migrate_employee_schema():
    """Add employee fields introduced after the existing SQLite tables were created."""
    inspector = inspect(db.engine)
    additions = {
        "employee_attendance": {
            "hours_worked": "FLOAT NOT NULL DEFAULT 0",
        },
        "employee_payroll_settings": {
            "working_days_per_week": "INTEGER NOT NULL DEFAULT 6",
            "daily_absent_deduction_mode": "VARCHAR(20) NOT NULL DEFAULT 'none'",
            "daily_absent_deduction_amount": "FLOAT NOT NULL DEFAULT 0",
            "weekly_absent_deduction_mode": "VARCHAR(20) NOT NULL DEFAULT 'none'",
            "weekly_absent_deduction_amount": "FLOAT NOT NULL DEFAULT 0",
            "hourly_absent_deduction_mode": "VARCHAR(20) NOT NULL DEFAULT 'none'",
            "hourly_absent_deduction_amount": "FLOAT NOT NULL DEFAULT 0",
            "monthly_absent_deduction_mode": "VARCHAR(20) NOT NULL DEFAULT 'none'",
            "monthly_absent_deduction_amount": "FLOAT NOT NULL DEFAULT 0",
            "standard_payment_amounts": "JSON NOT NULL DEFAULT '{}'",
        },
        "employee_payments": {
            "payment_type": "VARCHAR(20) NOT NULL DEFAULT 'salary'",
            "period_deduction_amount": "FLOAT NOT NULL DEFAULT 0",
            "note": "VARCHAR(255)",
            "request_id": "VARCHAR(80)",
            "contract_allocations": "JSON NOT NULL DEFAULT '[]'",
            "payroll_credit_applied": "FLOAT NOT NULL DEFAULT 0",
            "overdraft_amount": "FLOAT NOT NULL DEFAULT 0",
            "overdraft_action": "VARCHAR(20)",
        },
        "employee_profiles": {
            "contract_credit_balance": "FLOAT NOT NULL DEFAULT 0",
            "payroll_credit_balance": "FLOAT NOT NULL DEFAULT 0",
        },
    }

    newly_added = {}
    with db.engine.begin() as connection:
        for table_name, columns in additions.items():
            if not inspector.has_table(table_name):
                continue
            existing = {column["name"] for column in inspector.get_columns(table_name)}
            newly_added[table_name] = set()
            for column_name, definition in columns.items():
                if column_name not in existing:
                    connection.execute(text(
                        f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {definition}'
                    ))
                    newly_added[table_name].add(column_name)

        if inspector.has_table("employee_payments"):
            connection.execute(text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_employee_payment_request "
                "ON employee_payments (organization_id, employee_id, request_id)"
            ))

        settings_columns = newly_added.get("employee_payroll_settings", set())
        if settings_columns:
            for frequency in ("daily", "weekly", "hourly", "monthly"):
                mode_column = f"{frequency}_absent_deduction_mode"
                amount_column = f"{frequency}_absent_deduction_amount"
                if mode_column in settings_columns:
                    connection.execute(text(
                        f'UPDATE employee_payroll_settings SET "{mode_column}" = '
                        "CASE WHEN absent_deduction_mode = 'fixed' THEN 'fixed' ELSE 'none' END"
                    ))
                if amount_column in settings_columns:
                    connection.execute(text(
                        f'UPDATE employee_payroll_settings SET "{amount_column}" = '
                        "CASE WHEN absent_deduction_mode = 'fixed' THEN absent_deduction_amount ELSE 0 END"
                    ))
