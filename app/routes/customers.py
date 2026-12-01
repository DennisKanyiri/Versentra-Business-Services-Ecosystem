"""Organization-scoped tenant directory and lease onboarding."""

from functools import wraps

from flask import Blueprint, current_app, jsonify, render_template, request, session
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from .. import db
from ..models.core.business_connections import BusinessConnection, ConnectionStatus
from ..models.core.organization_modules import OrganizationModule, ModuleSubscriptionStatus
from ..models.core.users import User
from ..security.workspace_permissions import has_workspace_permission
from ..models.modules.property.leases import PropertyLease
from ..models.modules.property.policies import PropertyPolicy
from ..models.modules.property.properties import Property
from ..models.modules.property.tenants import Tenant
from ..models.modules.property.units import PropertyUnit
from ..models.modules.property.availability_requests import PropertyAvailabilityRequest


customers_bp = Blueprint("customers", __name__, url_prefix="/customers")

PROPERTY_MODULE_ID = "mod-property"
CONNECTION_STATUSES = ["Pending", "Active", "Suspended", "Revoked"]
BUSINESS_STATUSES = ["Active", "Inactive"]


def _organization_context():
    email = session.get("email")
    if not email:
        return None
    user = User.query.filter_by(email=email).first()
    return user.organization if user and user.organization_id else None


def _property_module(organization):
    if not organization:
        return None
    links = OrganizationModule.query.filter_by(organization_id=organization.id).all()
    active_statuses = (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
    modules = [
        link.module for link in links
        if link.status in active_statuses and link.module
    ]
    return next(
        (module for module in modules if "property" in module.name.casefold()
         or "real estate" in module.name.casefold()),
        None,
    )


def property_management_available(organization):
    """Shared by People navigation and customer routes."""
    return _property_module(organization) is not None


def _json(data=None, message=""):
    return jsonify({"status": "success", "data": data if data is not None else [], "message": message})


def _error(message, code=400):
    response = jsonify({"status": "error", "message": message})
    response.status_code = code
    return response


def require_permission(_code):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            organization = _organization_context()
            if not organization:
                return _error("Sign in with an organization account to access customers.", 401)
            user = User.query.filter_by(email=session.get("email")).first()
            module = _property_module(organization)
            if not user or not module:
                return _error("Tenant customers are not enabled for this organization.", 403)
            permission_codes = _customer_permission_codes(_code, request.endpoint)
            if not _can_access_any_customer_scope(user, module.id, permission_codes):
                return _error("You do not have permission to perform this customer action.", 403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def _customer_permission_codes(declared_code, endpoint):
    if declared_code.endswith(".view"):
        return ("property.tenants.view", "customers.view")
    if "delete" in (endpoint or ""):
        return ("property.tenants.delete", "customers.delete")
    if "invite" in (endpoint or "") or "connection" in (endpoint or ""):
        if "lifecycle" in (endpoint or "") or "link_connection" in (endpoint or "") or "unlink_connection" in (endpoint or ""):
            return ("property.tenants.edit", "customers.edit")
        return ("people.invite", "property.tenants.edit", "customers.edit")
    if endpoint and "create" in endpoint:
        return ("property.tenants.create", "customers.create")
    return ("property.tenants.edit", "customers.edit")


def _can_access_any_customer_scope(user, module_id, permission_codes):
    if any(has_workspace_permission(user, code) for code in permission_codes):
        return True
    if any(
        has_workspace_permission(user, code, module_id=module_id)
        for code in permission_codes
    ):
        return True
    properties = Property.query.filter_by(
        organization_id=user.organization_id, is_active=True
    ).with_entities(Property.id).all()
    return any(
        has_workspace_permission(
            user,
            code,
            module_id=module_id,
            resource_type="property",
            resource_id=property_row.id,
        )
        for property_row in properties
        for code in permission_codes
    )


def _tenant_in_scope(user, module_id, tenant, permission_codes):
    if any(has_workspace_permission(user, code) for code in permission_codes):
        return True
    lease = (
        PropertyLease.query.filter(PropertyLease.tenant_id == tenant.id)
        .order_by(PropertyLease.start_date.desc(), PropertyLease.id.desc())
        .first()
    )
    property_id = lease.property_id if lease else None
    if property_id is None:
        return False
    return any(
        has_workspace_permission(
            user, code, module_id=module_id,
            resource_type="property", resource_id=property_id,
        )
        for code in permission_codes
    )


def _tenant_property_access(user, module_id, property_id, *permission_codes):
    return any(has_workspace_permission(user, code) for code in permission_codes) or any(
        has_workspace_permission(
            user, code, module_id=module_id,
            resource_type="property", resource_id=property_id,
        )
        for code in permission_codes
    )


def _require_tenant_scope(user, module, tenant, *permission_codes):
    if _tenant_in_scope(user, module.id, tenant, permission_codes):
        return None
    return _error("Customer not found.", 404)


def _customer_or_404(customer_id, organization):
    try:
        tenant_id = int(customer_id)
    except (TypeError, ValueError):
        return None
    return Tenant.query.filter_by(id=tenant_id, organization_id=organization.id).first()


def _property_by_public_id(organization_id, public_id):
    property_row = Property.query.filter_by(
        organization_id=organization_id, public_id=public_id
    ).first()
    if property_row or not public_id.startswith("prop-"):
        return property_row
    try:
        property_id = int(public_id.removeprefix("prop-"))
    except ValueError:
        return None
    return Property.query.filter_by(
        id=property_id, organization_id=organization_id
    ).first()


def _status_label(status):
    return "Inactive" if (status or "").casefold() in ("inactive", "archived") else "Active"


def _connection_status(connection):
    if not connection:
        return None
    status = connection.status
    return getattr(status, "value", status)


def _serialize_customer(tenant, include_detail=False):
    lease = (
        PropertyLease.query.filter(
            PropertyLease.tenant_id == tenant.id,
            PropertyLease.status.in_(("active", "expiring_soon")),
        )
        .order_by(PropertyLease.start_date.desc(), PropertyLease.id.desc())
        .first()
    )
    property_name = lease.property.name if lease and lease.property else None
    unit_number = lease.unit.unit_number if lease and lease.unit else None
    connection = (
        BusinessConnection.query.filter_by(
            id=tenant.connection_id, organization_id=tenant.organization_id
        ).first()
        if tenant.connection_id else None
    )
    account = (
        User.query.filter_by(id=tenant.user_id, organization_id=tenant.organization_id).first()
        if tenant.user_id else None
    )
    result = {
        "id": str(tenant.id),
        "module_id": PROPERTY_MODULE_ID,
        "module_name": "Property Management",
        "relationship_label": "Tenant",
        "number": tenant.tenant_number,
        "name": tenant.legal_name,
        "email": tenant.email,
        "phone": tenant.phone,
        "status": _status_label(tenant.status),
        "connection_id": str(connection.id) if connection else None,
        "connection_status": _connection_status(connection),
        "has_account": bool(account),
        "account_name": account.name if account else None,
        "created_at": tenant.created_at.isoformat() if tenant.created_at else None,
        "property_name": property_name,
        "unit_number": unit_number,
        "unit_reference": tenant.unit_reference,
    }
    if include_detail:
        result.update({
            "extra_fields": {"unit_reference": tenant.unit_reference},
            "extra_field_schema": [
                {"name": "unit_reference", "label": "Property / Unit", "type": "text", "required": False}
            ],
            "connection": ({
                "id": str(connection.id),
                "status": _connection_status(connection),
                "relationship_type": connection.relationship_type,
                "created_at": connection.created_at.isoformat() if connection.created_at else None,
            } if connection else None),
            "account": ({"id": account.id, "name": account.name, "email": account.email} if account else None),
            "lease": ({
                "start_date": lease.start_date.isoformat() if lease.start_date else None,
                "rent": lease.rent,
                "status": lease.status,
            } if lease else None),
        })
    return result


def _enabled_property_module_id(organization):
    module = _property_module(organization)
    return module.id if module else None


@customers_bp.route("/", methods=["GET"])
@require_permission("customers.view")
def customers_page():
    organization = _organization_context()
    if not _property_module(organization):
        return _error("Customers are only available for organizations with Property Management enabled.", 403)
    return render_template(
        "dashboard/partials/customers.html",
        organization=organization,
        user_handoff=request.args.get("user_handoff") == "1",
        handoff_customer_type=request.args.get("customer_type", ""),
    )


@customers_bp.route("/api/meta", methods=["GET"])
@require_permission("customers.view")
def api_meta():
    organization = _organization_context()
    if not _property_module(organization):
        return _error("Tenant customers are not enabled for this organization.", 403)
    modules = [{
            "id": PROPERTY_MODULE_ID,
            "name": "Property Management",
            "relationship_type": "tenant",
            "relationship_label": "Tenant",
            "number_label": "Tenant Number",
            "name_label": "Tenant Name",
            "extra_fields": [
                {"name": "unit_reference", "label": "Property / Unit", "type": "text", "required": False}
            ],
        }]
    return _json({
        "modules": modules,
        "connection_statuses": CONNECTION_STATUSES,
        "business_statuses": BUSINESS_STATUSES,
    })


@customers_bp.route("/api/properties", methods=["GET"])
@require_permission("customers.view")
def api_list_available_properties():
    organization = _organization_context()
    if not _property_module(organization):
        return _error("Tenant customers are not enabled for this organization.", 403)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    properties = Property.query.filter_by(
        organization_id=organization.id, is_active=True
    ).order_by(Property.name).all()
    available = []
    for property_row in properties:
        if not _tenant_property_access(user, module.id, property_row.id, "property.tenants.view", "customers.view"):
            continue
        policy = PropertyPolicy.query.filter_by(property_id=property_row.id).first()
        units = PropertyUnit.query.filter_by(property_id=property_row.id).all()
        available_units = 0
        for unit in units:
            has_active_lease = PropertyLease.query.filter(
                PropertyLease.unit_id == unit.id,
                PropertyLease.status.in_(("active", "expiring_soon")),
            ).first() is not None
            if not has_active_lease and unit.status in ("vacant", "available") and policy and policy.is_configured:
                available_units += 1
        available.append({
            "id": property_row.public_id or f"prop-{property_row.id}",
            "name": property_row.name,
            "unit_count": len(units),
            "available_units": available_units,
            "policy_configured": bool(policy and policy.is_configured),
        })
    return _json(available)


@customers_bp.route("/api/properties/<property_id>/units", methods=["GET"])
@require_permission("customers.view")
def api_list_available_units(property_id):
    organization = _organization_context()
    if not _property_module(organization):
        return _error("Tenant customers are not enabled for this organization.", 403)
    property_row = _property_by_public_id(organization.id, property_id)
    if not property_row:
        return _error("Property not found.", 404)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    if not _tenant_property_access(
        user, module.id, property_row.id, "property.tenants.view", "customers.view"
    ):
        return _error("Property not found.", 404)
    policy = PropertyPolicy.query.filter_by(property_id=property_row.id).first()
    units = PropertyUnit.query.filter_by(
        property_id=property_row.id
    ).order_by(PropertyUnit.unit_number).all()
    result = []
    for unit in units:
        lease = PropertyLease.query.filter(
            PropertyLease.unit_id == unit.id,
            PropertyLease.status.in_(("active", "expiring_soon")),
        ).order_by(PropertyLease.start_date.desc(), PropertyLease.id.desc()).first()
        tenant = lease.tenant if lease else None
        status = "occupied" if lease else (unit.status or "vacant").casefold()
        is_assignable = (
            bool(policy and policy.is_configured)
            and not lease
            and status in ("vacant", "available")
        )
        result.append({
            "id": unit.public_id,
            "unit_number": unit.unit_number,
            "unit_type": unit.unit_type,
            "rent": unit.rent,
            "service_charge": unit.service_charge,
            "building_name": unit.building.name if unit.building else None,
            "status": status,
            "is_assignable": is_assignable,
            "occupant_name": tenant.legal_name if tenant else None,
        })
    return _json(result)


@customers_bp.route("/api", methods=["GET"])
@require_permission("customers.view")
def api_list_customers():
    organization = _organization_context()
    if not _property_module(organization):
        return _error("Tenant customers are not enabled for this organization.", 403)
    q = request.args.get("q", "").strip().casefold()
    status = request.args.get("status")
    connection_status = request.args.get("connection_status")
    has_account = request.args.get("has_account")
    module_id = request.args.get("module_id")
    sort = request.args.get("sort", "date_added")
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    permission_codes = ("property.tenants.view", "customers.view")
    rows = [
        _serialize_customer(tenant)
        for tenant in Tenant.query.filter_by(organization_id=organization.id).all()
        if _tenant_in_scope(user, module.id, tenant, permission_codes)
    ]
    if status and status != "all":
        rows = [row for row in rows if row["status"] == status]
    if module_id and module_id != "all":
        rows = [row for row in rows if row["module_id"] == module_id]
    if connection_status and connection_status != "all":
        rows = [row for row in rows if row["connection_status"] == connection_status]
    if has_account in ("true", "false"):
        rows = [row for row in rows if row["has_account"] == (has_account == "true")]
    if q:
        rows = [
            row for row in rows
            if q in " ".join(filter(None, (
                row["name"], row["email"], row["phone"], row["number"],
                row["property_name"], row["unit_number"],
            ))).casefold()
        ]
    sort_keys = {
        "name": lambda row: (row["name"] or "").casefold(),
        "date_added": lambda row: row["created_at"] or "",
        "status": lambda row: row["status"],
        "module": lambda row: row["module_name"],
    }
    rows.sort(key=sort_keys.get(sort, sort_keys["date_added"]), reverse=sort == "date_added")
    return _json(rows)


@customers_bp.route("/api/availability-requests", methods=["GET"])
@require_permission("customers.view")
def api_list_availability_requests():
    """Show confirmed mobile rental requests only within the viewer's scopes."""
    organization = _organization_context()
    module = _property_module(organization)
    user = User.query.filter_by(email=session.get("email")).first()
    if not organization or not module or not user:
        return _error("Tenant customers are not enabled for this organization.", 403)

    requests = (
        PropertyAvailabilityRequest.query
        .join(Property, Property.id == PropertyAvailabilityRequest.property_id)
        .options(
            joinedload(PropertyAvailabilityRequest.property),
            joinedload(PropertyAvailabilityRequest.unit),
        )
        .filter(
            Property.organization_id == organization.id,
            Property.is_active.is_(True),
            PropertyAvailabilityRequest.status == "available",
        )
        .order_by(
            PropertyAvailabilityRequest.created_at.desc(),
            PropertyAvailabilityRequest.id.desc(),
        )
        .limit(100)
        .all()
    )
    property_ids = {row.property_id for row in requests}
    unit_ids = {row.unit_id for row in requests}
    policies = {
        policy.property_id: policy
        for policy in PropertyPolicy.query.filter(
            PropertyPolicy.property_id.in_(property_ids)
        ).all()
    } if property_ids else {}
    occupied_unit_ids = {
        row.unit_id
        for row in PropertyLease.query.filter(
            PropertyLease.unit_id.in_(unit_ids),
            PropertyLease.status.in_(("active", "expiring_soon")),
        ).with_entities(PropertyLease.unit_id).all()
    } if unit_ids else set()
    result = []
    for availability_request in requests:
        property_row = availability_request.property
        unit = availability_request.unit
        if not _tenant_property_access(
            user, module.id, property_row.id, "property.tenants.view", "customers.view"
        ):
            continue
        vacant = (
            unit.id not in occupied_unit_ids
            and (unit.status or "").casefold() in {"vacant", "available"}
        )
        can_assign = (
            vacant
            and bool(policies.get(property_row.id) and policies[property_row.id].is_configured)
            and has_workspace_permission(
                user,
                "property.leases.create",
                module_id=module.id,
                resource_type="property",
                resource_id=property_row.id,
            )
        )
        can_cancel = any(
            has_workspace_permission(
                user,
                code,
                module_id=module.id,
                resource_type="property",
                resource_id=property_row.id,
            )
            for code in ("property.leases.create", "property.tenants.edit", "customers.edit")
        )
        result.append({
            "id": availability_request.public_id,
            "requester_name": availability_request.requester_name,
            "requester_phone": availability_request.requester_phone,
            "requester_email": availability_request.requester_email,
            "has_verified_account": (
                availability_request.requester_user_id is not None
                or availability_request.requester_mobile_user_id is not None
            ),
            "created_at": availability_request.created_at.isoformat() if availability_request.created_at else None,
            "property_id": property_row.public_id or f"prop-{property_row.id}",
            "property_name": property_row.name,
            "unit_id": unit.public_id or f"unit-{unit.id}",
            "unit_number": unit.unit_number,
            "unit_type": unit.unit_type,
            "rent": float(unit.rent or 0),
            "can_assign": can_assign,
            "can_cancel": can_cancel,
            "unit_vacant": vacant,
        })
    return _json(result)


@customers_bp.route("/api/availability-requests/<string:request_public_id>/cancel", methods=["POST"])
@require_permission("customers.view")
def api_cancel_availability_request(request_public_id):
    organization = _organization_context()
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    availability_request = PropertyAvailabilityRequest.query.filter_by(
        public_id=request_public_id
    ).with_for_update().first()
    if (
        not organization
        or not user
        or not module
        or availability_request is None
        or availability_request.property.organization_id != organization.id
    ):
        return _error("Rental request not found.", 404)
    if not _tenant_property_access(
        user,
        module.id,
        availability_request.property_id,
        "property.leases.create",
        "property.tenants.edit",
        "customers.edit",
    ):
        return _error("Rental request not found.", 404)
    if availability_request.status != "available":
        return _error("This rental request is no longer awaiting assignment.", 409)

    availability_request.status = "cancelled"
    availability_request.reviewed_by_user_id = user.id
    availability_request.decision_message = "The property cancelled this rental request."
    availability_request.decided_at = datetime.utcnow()
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Unable to cancel rental availability request %s.", request_public_id
        )
        return _error("The rental request could not be cancelled. Please try again.", 500)
    return _json({"id": availability_request.public_id, "status": availability_request.status}, "Rental request cancelled.")


@customers_bp.route("/api/by-public-id", methods=["GET"])
@require_permission("customers.view")
def api_get_customer_by_public_id():
    organization = _organization_context()
    public_id = (request.args.get("public_id") or "").strip()
    tenant = Tenant.query.filter_by(organization_id=organization.id, public_id=public_id).first()
    if not tenant:
        return _error("Tenant not found.", 404)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    if not _tenant_in_scope(user, module.id, tenant, ("property.tenants.view", "customers.view")):
        return _error("Tenant not found.", 404)
    return _json(_serialize_customer(tenant, include_detail=True))


@customers_bp.route("/<customer_id>", methods=["GET"])
@require_permission("customers.view")
def api_get_customer(customer_id):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    if not tenant:
        return _error("Customer not found.", 404)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    if not _tenant_in_scope(user, module.id, tenant, ("property.tenants.view", "customers.view")):
        return _error("Customer not found.", 404)
    return _json(_serialize_customer(tenant, include_detail=True))


@customers_bp.route("/api", methods=["POST"])
@require_permission("customers.manage")
def api_create_customer():
    return _error(
        "Create tenants by selecting a property and vacant unit so an active lease is recorded.",
        409,
    )


@customers_bp.route("/<customer_id>/update", methods=["POST"])
@require_permission("customers.manage")
def api_update_customer(customer_id):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    if not tenant:
        return _error("Customer not found.", 404)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    denied = _require_tenant_scope(
        user, module, tenant, "property.tenants.edit", "customers.edit"
    )
    if denied:
        return denied
    payload = request.get_json(silent=True) or {}
    name = payload.get("name")
    if name is not None:
        if not isinstance(name, str) or not name.strip():
            return _error("Tenant name cannot be empty.")
        tenant.legal_name = name.strip()
    if "email" in payload:
        tenant.email = (payload.get("email") or "").strip() or None
    if "phone" in payload:
        tenant.phone = (payload.get("phone") or "").strip() or None
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to update property tenant %s.", tenant.id)
        return _error("Tenant details could not be saved. Please try again.", 500)
    return _json(_serialize_customer(tenant, include_detail=True), "Tenant updated.")


@customers_bp.route("/<customer_id>/status", methods=["POST"])
@require_permission("customers.manage")
def api_toggle_customer_status(customer_id):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    if not tenant:
        return _error("Customer not found.", 404)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    denied = _require_tenant_scope(
        user, module, tenant, "property.tenants.edit", "customers.edit"
    )
    if denied:
        return denied
    status = (request.get_json(silent=True) or {}).get("status")
    if status not in BUSINESS_STATUSES:
        return _error("Unknown status.")
    tenant.status = "active" if status == "Active" else "inactive"
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to change tenant status for %s.", tenant.id)
        return _error("Tenant status could not be saved. Please try again.", 500)
    return _json(_serialize_customer(tenant, include_detail=True), f"Status set to {status}.")


@customers_bp.route("/<customer_id>/delete", methods=["POST"])
@require_permission("customers.manage")
def api_delete_customer(customer_id):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    if not tenant:
        return _error("Customer not found.", 404)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    denied = _require_tenant_scope(
        user, module, tenant, "property.tenants.delete", "customers.delete"
    )
    if denied:
        return denied
    tenant.status = "inactive"
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to deactivate property tenant %s.", tenant.id)
        return _error("Tenant could not be deactivated. Please try again.", 500)
    return _json(_serialize_customer(tenant, include_detail=True), "Tenant deactivated; lease history was preserved.")


@customers_bp.route("/<customer_id>/connection/invite", methods=["POST"])
@require_permission("customers.manage")
def api_invite_connection(customer_id):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    module_id = _enabled_property_module_id(organization)
    if not tenant:
        return _error("Customer not found.", 404)
    user = User.query.filter_by(email=session.get("email")).first()
    module = _property_module(organization)
    denied = _require_tenant_scope(
        user, module, tenant, "people.invite", "property.tenants.edit", "customers.edit"
    )
    if denied:
        return denied
    if not module_id:
        return _error("Tenant customers are not enabled for this organization.", 403)
    if tenant.connection_id:
        return _error("This tenant already has a mobile connection.")
    connection = BusinessConnection(
        organization_id=organization.id,
        module_id=module_id,
        relationship_type="tenant",
        status=ConnectionStatus.PENDING,
    )
    try:
        db.session.add(connection)
        db.session.flush()
        tenant.connection_id = connection.id
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to stage a mobile connection for tenant %s.", tenant.id)
        return _error("The mobile connection could not be saved. Please try again.", 500)
    return _json(
        _serialize_customer(tenant, include_detail=True),
        "A pending mobile connection was saved. Invitation generation and delivery are not enabled yet.",
    )


@customers_bp.route("/<customer_id>/connection/link", methods=["POST"])
@require_permission("customers.manage")
def api_link_connection(customer_id):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    if not tenant:
        return _error("Customer not found.", 404)
    module = _property_module(organization)
    user = User.query.filter_by(email=session.get("email")).first()
    denied = _require_tenant_scope(
        user, module, tenant, "property.tenants.edit", "customers.edit"
    )
    if denied:
        return denied
    return _error(
        "Direct account linking is disabled. Mobile access will use an organization invitation code.",
        409,
    )


@customers_bp.route("/<customer_id>/connection/unlink", methods=["POST"])
@require_permission("customers.manage")
def api_unlink_connection(customer_id):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    if not tenant:
        return _error("Customer not found.", 404)
    module = _property_module(organization)
    user = User.query.filter_by(email=session.get("email")).first()
    denied = _require_tenant_scope(
        user, module, tenant, "property.tenants.edit", "customers.edit"
    )
    if denied:
        return denied
    return _error("Direct account unlinking is not available for tenant invitation connections.", 409)


@customers_bp.route("/<customer_id>/connection/<action>", methods=["POST"])
@require_permission("customers.manage")
def api_connection_lifecycle(customer_id, action):
    organization = _organization_context()
    tenant = _customer_or_404(customer_id, organization)
    if not tenant or not tenant.connection_id:
        return _error("This tenant has no connection to update.", 404)
    module = _property_module(organization)
    user = User.query.filter_by(email=session.get("email")).first()
    denied = _require_tenant_scope(
        user, module, tenant, "property.tenants.edit", "customers.edit"
    )
    if denied:
        return denied
    new_status = {
        "suspend": ConnectionStatus.SUSPENDED,
        "revoke": ConnectionStatus.REVOKED,
        "reactivate": ConnectionStatus.PENDING,
    }.get(action)
    if not new_status:
        return _error("Unknown action.", 404)
    connection = db.session.get(BusinessConnection, tenant.connection_id)
    if not connection or connection.organization_id != organization.id:
        return _error("This tenant has no connection to update.", 404)
    connection.status = new_status
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to update tenant connection %s.", connection.id)
        return _error("The connection could not be updated. Please try again.", 500)
    return _json(_serialize_customer(tenant, include_detail=True), f"Connection {_connection_status(connection).lower()}.")


@customers_bp.route("/api/users/search", methods=["GET"])
@require_permission("customers.manage")
def api_search_users():
    return _json([])
