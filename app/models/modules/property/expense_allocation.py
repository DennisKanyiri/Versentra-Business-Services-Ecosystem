"""Shared calculations for property expense recovery through lease charges."""

from datetime import date, datetime, timedelta


def _value(record, name, default=None):
    if isinstance(record, dict):
        return record.get(name, default)
    return getattr(record, name, default)


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except (TypeError, ValueError):
        return None


def expense_applies_to_unit(expense, unit):
    unit_id = _value(unit, "id")
    unit_public_id = _value(unit, "public_id")
    unit_ids = {str(value) for value in (unit_id, unit_public_id) if value is not None}

    direct_unit_id = _value(expense, "unit_id")
    if direct_unit_id is not None:
        return str(direct_unit_id) in unit_ids

    if str(_value(expense, "property_id")) != str(_value(unit, "property_id")):
        return False

    mode = _value(expense, "allocation_mode", "none") or "none"
    selected = {str(value) for value in (_value(expense, "unit_ids", []) or [])}
    is_selected = bool(unit_ids & selected)
    if mode == "include":
        return is_selected
    if mode == "exclude":
        return not is_selected
    return mode == "all"


def expense_amount_per_lease(expense, active_lease_count=1):
    """Return the configured per-lease amount before frequency conversion.

    Older expense rows have no allocation basis. They retain the former
    behavior: apply the full entered amount to each affected lease.
    """
    basis = _value(expense, "allocation_basis", "per_lease") or "per_lease"
    cost = float(_value(expense, "amount", 0) or 0)
    if basis == "split":
        return cost / max(int(active_lease_count or 0), 1)
    configured_charge = _value(expense, "lease_charge_amount")
    return float(configured_charge if configured_charge is not None else cost)


def expense_monthly_amount_per_lease(expense, active_lease_count=1):
    amount = expense_amount_per_lease(expense, active_lease_count)
    if not _value(expense, "recurring", False):
        return amount
    frequency = _value(expense, "frequency", "Monthly") or "Monthly"
    return amount * {
        "Daily": 365 / 12,
        "Weekly": 52 / 12,
        "Monthly": 1,
        "Quarterly": 1 / 3,
        "Annually": 1 / 12,
        "One-time": 1,
    }.get(frequency, 1)


def expense_lease_count(expense, leases, unit_resolver, period_start, period_end):
    """Count active, affected leases overlapping a half-open date period."""
    count = 0
    for lease in leases:
        status = str(_value(lease, "status", "")).strip().lower()
        if status not in {"active", "expiring_soon", "expired", "terminated", "renewed"}:
            continue
        lease_start = _date(_value(lease, "start_date"))
        lease_end = _date(_value(lease, "end_date")) or _date(_value(lease, "terminated_at"))
        if lease_start and lease_start >= period_end:
            continue
        if lease_end and lease_end + timedelta(days=1) <= period_start:
            continue
        unit = unit_resolver(lease)
        if unit is not None and expense_applies_to_unit(expense, unit):
            count += 1
    return count


def period_window(period, frequency="Monthly", fallback=None):
    """Convert an existing property billing label to its date interval."""
    try:
        if frequency == "Daily":
            start = date.fromisoformat(str(period))
            return start, start + timedelta(days=1)
        if frequency == "Weekly":
            year, week = str(period).split("-W", 1)
            start = date.fromisocalendar(int(year), int(week), 1)
            return start, start + timedelta(days=7)
        if frequency == "Quarterly":
            quarter, year = str(period).split(" ", 1)
            month = (int(quarter[1:]) - 1) * 3 + 1
            start = date(int(year), month, 1)
            end_month = month + 3
            end = date(start.year + (end_month > 12), (end_month - 1) % 12 + 1, 1)
            return start, end
        if frequency == "Annually":
            start = date(int(period), 1, 1)
            return start, date(start.year + 1, 1, 1)
        start = datetime.strptime(str(period), "%B %Y").date().replace(day=1)
        end = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
        return start, end
    except (TypeError, ValueError, OverflowError):
        start = _date(fallback) or date.today()
        start = start.replace(day=1)
        return start, date(start.year + (start.month == 12), start.month % 12 + 1, 1)
