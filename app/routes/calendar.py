import re
from datetime import datetime, timedelta

from flask import Blueprint, current_app, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy.exc import SQLAlchemyError

from ..models import db
from ..models.core.branches import Branch
from ..models.core.calendar_event import CalendarEvent
from ..models.core.modules import Module
from ..models.core.organization_modules import OrganizationModule
from ..models.core.organizations import ManagementScope, Organization
from ..models.core.users import AccountStatus, User
from ..models.modules.construction.projects import ConstructionSite
from ..models.modules.property.properties import Property
from ..security.workspace_permissions import (
    account_accessible_module_ids,
    has_workspace_permission,
    is_initial_workspace_owner,
    single_account_module_id,
)


calendar_bp = Blueprint("calendar", __name__)
_ACTIVE_SUBSCRIPTIONS = {"active", "trial"}
_EVENT_CATEGORIES = {
    "general",
    "inspection",
    "meeting",
    "maintenance",
    "farm",
    "inventory",
    "payment",
}


def _enum_value(value):
    return getattr(value, "value", value)


def _domain_for_name(name):
    normalized = re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()
    if "construct" in normalized:
        return "construction"
    if "property" in normalized or "rental" in normalized or "real estate" in normalized:
        return "property"
    if "retail" in normalized or "commerce" in normalized:
        return "retail"
    if "farm" in normalized or "agricultur" in normalized:
        return "farm"
    if "education" in normalized or "school" in normalized:
        return "education"
    return re.sub(r"\s+", "-", normalized) or "other"


def _calendar_modules(organization, user=None):
    links = (
        OrganizationModule.query
        .filter_by(organization_id=organization.id)
        .order_by(OrganizationModule.id)
        .all()
    )
    modules = []
    seen = set()
    for link in links:
        status = str(_enum_value(link.status)).lower()
        module = link.module or db.session.get(Module, link.module_id)
        if status not in _ACTIVE_SUBSCRIPTIONS or module is None or module.id in seen:
            continue
        seen.add(module.id)
        modules.append({
            "id": module.id,
            "name": module.name,
            "domain": _domain_for_name(module.name),
            "units": _calendar_units(organization.id, module.id, _domain_for_name(module.name)),
        })

    user = user or getattr(g, "calendar_user", None)
    if user and not is_initial_workspace_owner(user):
        account_module_ids = account_accessible_module_ids(
            user,
            [module["id"] for module in modules],
        )
        selected_module_id = single_account_module_id(
            user,
            account_module_ids or [module["id"] for module in modules],
        )
        return [module for module in modules if module["id"] == selected_module_id]
    if _enum_value(organization.management_scope) == ManagementScope.SINGLE_DOMAIN.value and modules:
        return modules[:1]
    return modules


def _calendar_units(organization_id, module_id, domain):
    if domain == "construction":
        rows = (
            ConstructionSite.query
            .filter_by(organization_id=organization_id)
            .filter(ConstructionSite.archived_at.is_(None))
            .order_by(ConstructionSite.name)
            .all()
        )
    elif domain == "property":
        rows = (
            Property.query
            .filter_by(organization_id=organization_id)
            .filter(Property.archived_at.is_(None), Property.is_active.is_(True))
            .order_by(Property.name)
            .all()
        )
    else:
        rows = (
            Branch.query
            .filter_by(organization_id=organization_id, module_id=module_id, is_active=True)
            .order_by(Branch.name)
            .all()
        )
    return [{"id": str(row.id), "name": row.name} for row in rows]


def _calendar_identity():
    return getattr(g, "calendar_user", None), getattr(g, "calendar_organization", None)


def _calendar_single_domain(user, organization):
    return (
        _enum_value(organization.management_scope) == ManagementScope.SINGLE_DOMAIN.value
        or not is_initial_workspace_owner(user)
    )


def _calendar_scope_allowed(user, permission_code, module_id=None, unit_id=None):
    if module_id is None:
        return has_workspace_permission(user, permission_code)
    module = db.session.get(Module, module_id)
    if module is None:
        return False
    resource_type = {
        "construction": "site",
        "property": "property",
    }.get(_domain_for_name(module.name), "branch")
    if unit_id in (None, ""):
        return has_workspace_permission(
            user, permission_code, module_id=module.id
        )
    try:
        resource_id = int(unit_id)
    except (TypeError, ValueError):
        return False
    return has_workspace_permission(
        user,
        permission_code,
        module_id=module.id,
        resource_type=resource_type,
        resource_id=resource_id,
    )


def _visible_calendar_modules(user, organization):
    visible = []
    for module in _calendar_modules(organization, user):
        if _calendar_scope_allowed(user, "calendar.view", module["id"]):
            visible.append(module)
            continue
        units = [
            unit for unit in module["units"]
            if _calendar_scope_allowed(
                user, "calendar.view", module["id"], unit["id"]
            )
        ]
        if units:
            visible.append({**module, "units": units})
    return visible


def _event_visible_to_user(user, event):
    return _calendar_scope_allowed(
        user, "calendar.view", event.module_id, event.unit_id
    )


@calendar_bp.before_request
def load_calendar_identity():
    email = session.get("email")
    if not email:
        if "/api/calendar/" in request.path:
            return jsonify({"success": False, "error": "Sign in to access the calendar."}), 401
        return redirect(url_for("home.home"))

    user = User.query.filter_by(email=email).first()
    if (
        user is None
        or user.organization_id is None
        or user.account_status != AccountStatus.ACTIVE
    ):
        session.clear()
        if "/api/calendar/" in request.path:
            return jsonify({"success": False, "error": "An active organization account is required."}), 403
        return redirect(url_for("home.home"))

    organization = db.session.get(Organization, user.organization_id)
    if organization is None:
        if "/api/calendar/" in request.path:
            return jsonify({"success": False, "error": "The user's organization could not be found."}), 403
        return redirect(url_for("home.home"))

    g.calendar_user = user
    g.calendar_organization = organization
    if request.endpoint == "calendar.calendar" and not has_workspace_permission(
        user, "calendar.view"
    ):
        return "You do not have permission to view the calendar.", 403


def _error(message, status=400):
    return jsonify({"success": False, "error": message}), status


def _parse_datetime(value):
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.replace(tzinfo=None)
    return parsed


def _resolve_scope(organization, modules, module_id, unit_id, single_domain=None):
    if single_domain is None:
        single_domain = _enum_value(organization.management_scope) == ManagementScope.SINGLE_DOMAIN.value
    if module_id in (None, "") and single_domain and modules:
        module_id = modules[0]["id"]

    module = next(
        (item for item in modules if str(item["id"]) == str(module_id)),
        None,
    ) if module_id not in (None, "") else None
    if module_id not in (None, "") and module is None:
        return None, None, "Select an enabled business domain."
    if single_domain and modules and (module is None or module["id"] != modules[0]["id"]):
        return None, None, "This calendar is limited to the organization's enabled business domain."

    normalized_unit_id = str(unit_id or "")
    if normalized_unit_id and module is None:
        return None, None, "Choose a business domain before selecting an operating unit."
    if normalized_unit_id and not any(unit["id"] == normalized_unit_id for unit in module["units"]):
        return None, None, "Select an operating unit in the chosen business domain."
    return module, normalized_unit_id, None


def _serialize_event(event, modules=None, viewer_id=None, can_edit=False):
    module = next(
        (item for item in (modules or []) if item["id"] == event.module_id),
        None,
    )
    if event.module_id and module is None:
        related_module = db.session.get(Module, event.module_id)
        module_name = related_module.name if related_module else "Business domain"
    else:
        module_name = module["name"] if module else "Entire organization"
    unit_name = ""
    if module and event.unit_id:
        unit = next((item for item in module["units"] if item["id"] == event.unit_id), None)
        unit_name = unit["name"] if unit else ""
    return {
        "id": str(event.id),
        "title": event.title,
        "description": event.description or "",
        "start": event.starts_at.isoformat(timespec="minutes"),
        "end": event.ends_at.isoformat(timespec="minutes"),
        "module_id": event.module_id,
        "unit_id": event.unit_id or "",
        "module": module_name,
        "unit": unit_name,
        "category": event.category,
        "source": "uoms",
        "status": event.status,
        "color": event.color,
        "can_edit": bool(can_edit),
    }


def _validate_event_payload(data, organization, modules, existing=None, single_domain=False):
    title = str(data.get("title", existing.title if existing else "") or "").strip()
    if not title:
        return None, "Add an activity title."
    if len(title) > 180:
        return None, "Activity titles must be 180 characters or fewer."

    start = _parse_datetime(data.get("start", existing.starts_at.isoformat() if existing else ""))
    end = _parse_datetime(data.get("end", existing.ends_at.isoformat() if existing else ""))
    if start is None or end is None:
        return None, "Enter valid start and end dates."
    if end <= start:
        return None, "The end time must be after the start time."

    previous_module_id = existing.module_id if existing else None
    submitted_module_id = data.get("module_id", previous_module_id)
    if submitted_module_id in ("", None):
        submitted_module_id = None
    if existing and "module_id" in data and submitted_module_id != previous_module_id and "unit_id" not in data:
        submitted_unit_id = ""
    else:
        submitted_unit_id = data.get("unit_id", existing.unit_id if existing else "")
    module, unit_id, scope_error = _resolve_scope(
        organization,
        modules,
        submitted_module_id,
        submitted_unit_id,
        single_domain=single_domain,
    )
    if scope_error:
        return None, scope_error

    category = str(data.get("category", existing.category if existing else "general") or "general").strip().lower()
    if category not in _EVENT_CATEGORIES:
        return None, "Choose a supported activity category."
    status = str(data.get("status", existing.status if existing else "scheduled") or "scheduled").strip().lower()
    if status not in {"scheduled", "completed", "cancelled"}:
        return None, "Choose a supported activity status."
    color = str(data.get("color", existing.color if existing else "#2563eb") or "#2563eb").strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        return None, "Choose a valid activity color."

    description = str(data.get("description", existing.description if existing else "") or "").strip()
    if len(description) > 5000:
        return None, "Activity descriptions must be 5,000 characters or fewer."

    return {
        "title": title,
        "description": description,
        "starts_at": start,
        "ends_at": end,
        "module_id": module["id"] if module else None,
        "unit_id": unit_id,
        "category": category,
        "status": status,
        "color": color,
    }, None


def _event_for_organization(event_id, organization_id):
    try:
        parsed_id = int(event_id)
    except (TypeError, ValueError):
        return None
    return CalendarEvent.query.filter_by(id=parsed_id, organization_id=organization_id).first()


def _commit_calendar_change():
    try:
        db.session.commit()
        return None
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to persist calendar event.")
        return _error("Unable to save the calendar activity. Please try again.", 500)


@calendar_bp.route("/calendar")
def calendar():
    user, organization = _calendar_identity()
    return render_template(
        "dashboard/partials/calendar.html",
        organization=organization,
        single_domain=_calendar_single_domain(user, organization),
    )


@calendar_bp.route("/api/calendar/scope")
def calendar_scope():
    user, organization = _calendar_identity()
    modules = _visible_calendar_modules(user, organization)
    return jsonify({
        "organization": {"id": organization.id, "name": organization.name},
        "management_scope": (
            ManagementScope.SINGLE_DOMAIN.value
            if _calendar_single_domain(user, organization)
            else _enum_value(organization.management_scope)
        ),
        "modules": modules,
    })


@calendar_bp.route("/api/calendar/events")
def calendar_events():
    user, organization = _calendar_identity()
    modules = _calendar_modules(organization, user)
    single_domain = _calendar_single_domain(user, organization)
    query = CalendarEvent.query.filter_by(organization_id=organization.id)

    module_id = request.args.get("module_id")
    unit_id = request.args.get("unit_id")
    if (
        not module_id
        and not unit_id
        and single_domain
        and modules
    ):
        module_id = str(modules[0]["id"])
    if module_id or unit_id:
        module, normalized_unit, scope_error = _resolve_scope(
            organization,
            modules,
            module_id,
            unit_id,
            single_domain=single_domain,
        )
        if scope_error:
            return _error(scope_error, 422)
        if module:
            if normalized_unit and not _calendar_scope_allowed(
                user, "calendar.view", module["id"], normalized_unit
            ):
                return _error("You do not have permission to view this calendar scope.", 403)
            if not normalized_unit and not _calendar_scope_allowed(
                user, "calendar.view", module["id"]
            ):
                query = query.filter(CalendarEvent.unit_id != "")
            query = query.filter(CalendarEvent.module_id == module["id"])
        elif not single_domain:
            query = query.filter(CalendarEvent.module_id.is_(None))
        if normalized_unit:
            query = query.filter(CalendarEvent.unit_id == normalized_unit)

    start_value = request.args.get("start")
    end_value = request.args.get("end")
    range_start = None
    range_end = None
    if start_value:
        range_start = _parse_datetime(start_value)
        if range_start is None:
            return _error("Enter a valid calendar range start.")
    if end_value:
        range_end = _parse_datetime(end_value)
        if range_end is None:
            return _error("Enter a valid calendar range end.")
    if range_start and range_end and range_end <= range_start:
        return _error("The calendar range end must be after its start.", 422)
    if range_start:
        query = query.filter(CalendarEvent.ends_at >= range_start)
    if range_end:
        query = query.filter(CalendarEvent.starts_at < range_end)
    if single_domain and not modules:
        query = query.filter(CalendarEvent.id == -1)
    events = [
        event
        for event in query.order_by(CalendarEvent.starts_at, CalendarEvent.id).all()
        if _event_visible_to_user(user, event)
    ]
    visible_modules = _visible_calendar_modules(user, organization)
    return jsonify({"events": [
        _serialize_event(
            event,
            visible_modules,
            user.id,
            can_edit=_calendar_scope_allowed(
                user, "calendar.edit", event.module_id, event.unit_id
            ),
        )
        for event in events
    ]})


@calendar_bp.route("/api/calendar/events/create", methods=["POST"])
def create_calendar_event():
    user, organization = _calendar_identity()
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit the activity details as JSON.")
    modules = _calendar_modules(organization, user)
    values, validation_error = _validate_event_payload(
        data,
        organization,
        modules,
        single_domain=_calendar_single_domain(user, organization),
    )
    if validation_error:
        return _error(validation_error, 422)
    if not _calendar_scope_allowed(
        user, "calendar.create", values["module_id"], values["unit_id"]
    ):
        return _error("You do not have permission to create activities in this scope.", 403)
    event = CalendarEvent(
        organization_id=organization.id,
        created_by_id=user.id,
        **values,
    )
    db.session.add(event)
    save_error = _commit_calendar_change()
    if save_error:
        return save_error
    return jsonify({
        "success": True,
        "event": _serialize_event(event, modules, user.id),
        "integrations": {
            "in_app_visibility": "organization",
            "whatsapp": "share_link",
            "role_targeting": "pending_rbac",
            "read_receipts": "pending_notifications",
            "automated_messaging": "pending_whatsapp_gmail_integrations",
        },
    }), 201


@calendar_bp.route("/api/calendar/events/<int:event_id>", methods=["PATCH"])
def update_calendar_event(event_id):
    user, organization = _calendar_identity()
    event = _event_for_organization(event_id, organization.id)
    if event is None:
        return _error("Calendar activity not found.", 404)
    if not _calendar_scope_allowed(user, "calendar.edit", event.module_id, event.unit_id):
        return _error("You do not have permission to edit this activity.", 403)
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return _error("Submit the activity changes as JSON.")
    modules = _calendar_modules(organization, user)
    if (
        not is_initial_workspace_owner(user)
        and event.module_id not in {module["id"] for module in modules}
    ):
        return _error("Calendar activity not found in your business domain.", 404)
    values, validation_error = _validate_event_payload(
        data,
        organization,
        modules,
        event,
        single_domain=_calendar_single_domain(user, organization),
    )
    if validation_error:
        return _error(validation_error, 422)
    if not _calendar_scope_allowed(
        user, "calendar.edit", values["module_id"], values["unit_id"]
    ):
        return _error("You do not have permission to move this activity to that scope.", 403)
    for key, value in values.items():
        setattr(event, key, value)
    save_error = _commit_calendar_change()
    if save_error:
        return save_error
    return jsonify({"success": True, "event": _serialize_event(event, modules, user.id)})


@calendar_bp.route("/api/calendar/events/<int:event_id>", methods=["DELETE"])
def delete_calendar_event(event_id):
    user, organization = _calendar_identity()
    event = _event_for_organization(event_id, organization.id)
    if event is None:
        return _error("Calendar activity not found.", 404)
    modules = _calendar_modules(organization, user)
    if (
        not is_initial_workspace_owner(user)
        and event.module_id not in {module["id"] for module in modules}
    ):
        return _error("Calendar activity not found in your business domain.", 404)
    if not _calendar_scope_allowed(user, "calendar.delete", event.module_id, event.unit_id):
        return _error("You do not have permission to delete this activity.", 403)
    db.session.delete(event)
    save_error = _commit_calendar_change()
    if save_error:
        return save_error
    return jsonify({"success": True})


@calendar_bp.route("/api/calendar/notifications")
def calendar_notifications():
    user, organization = _calendar_identity()
    modules = _calendar_modules(organization, user)
    single_domain = _calendar_single_domain(user, organization)
    now = datetime.now().replace(second=0, microsecond=0)
    horizon = now + timedelta(days=30)
    query = (
        CalendarEvent.query
        .filter(
            CalendarEvent.organization_id == organization.id,
            CalendarEvent.status == "scheduled",
            CalendarEvent.ends_at >= now,
            CalendarEvent.starts_at < horizon,
        )
        .order_by(CalendarEvent.starts_at, CalendarEvent.id)
    )
    if single_domain and modules:
        query = query.filter(CalendarEvent.module_id == modules[0]["id"])
    elif single_domain:
        query = query.filter(CalendarEvent.id == -1)
    events = [
        event for event in query.limit(50).all()
        if _event_visible_to_user(user, event)
    ]
    visible_modules = _visible_calendar_modules(user, organization)
    return jsonify({
        "events": [
            _serialize_event(
                event,
                visible_modules,
                user.id,
                can_edit=_calendar_scope_allowed(
                    user, "calendar.edit", event.module_id, event.unit_id
                ),
            )
            for event in events
        ],
        "delivery": {
            "scope": "organization",
            "role_targeting": "pending_rbac",
            "read_receipts": "pending_notifications",
        },
    })
