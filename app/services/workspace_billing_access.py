"""Read the workspace and per-module access grants from billing snapshots."""

from datetime import datetime, timezone


def parse_access_datetime(value):
    if isinstance(value, datetime):
        result = value
    elif value:
        try:
            result = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    else:
        return None
    if result.tzinfo is not None:
        return result.astimezone(timezone.utc).replace(tzinfo=None)
    return result


def workspace_access_until(state):
    if not isinstance(state, dict):
        return None
    if state.get("paid_through"):
        return parse_access_datetime(state.get("paid_through"))
    return parse_access_datetime(state.get("trial_ends_at"))


def workspace_access_is_current(state, now=None):
    now = now or datetime.utcnow()
    until = workspace_access_until(state)
    return bool(until and until > now)


def module_access_map(state, configured_module_ids=()):
    """Return explicit entitlements, with a safe migration path for old snapshots.

    Existing subscriptions treated their saved module list as one paid bundle.
    Preserve that historical grant once, while newly added modules stay unpaid.
    """
    if not isinstance(state, dict):
        return {}
    current = state.get("module_access")
    if isinstance(current, dict):
        return {str(key): value for key, value in current.items()}

    until = workspace_access_until(state)
    if not until:
        return {}
    included = {str(value) for value in (state.get("module_ids") or [])}
    if state.get("payment_status") == "trial":
        included.update(str(value) for value in configured_module_ids)
    return {module_id: until.isoformat() for module_id in included}


def module_access_until(state, module_id, configured_module_ids=()):
    access = module_access_map(state, configured_module_ids)
    module_until = parse_access_datetime(access.get(str(module_id)))
    workspace_until = workspace_access_until(state)
    if module_until and workspace_until:
        return min(module_until, workspace_until)
    return None


def module_access_is_current(state, module_id, now=None, configured_module_ids=()):
    now = now or datetime.utcnow()
    if not workspace_access_is_current(state, now):
        return False
    until = module_access_until(state, module_id, configured_module_ids)
    return bool(until and until > now)
