"""Tenant-scoped Retail & Commerce APIs."""

from __future__ import annotations

import math
import uuid
from datetime import date, datetime, time

from flask import Blueprint, jsonify, render_template, request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .. import db
from ..models.core.branches import Branch
from ..models.core.employee_attendance import EmployeeAttendance
from ..models.core.employee_profile import EmployeeProfile
from ..models.core.employees import Employee
from ..models.core.modules import Module, ModuleStatus
from ..models.core.organizations import OrganizationStatus
from ..models.core.organization_modules import ModuleSubscriptionStatus, OrganizationModule
from ..models.core.users import AccountStatus
from ..models.modules.retail.customers import RetailCustomer
from ..models.modules.retail.entities import (
    RetailActivity,
    RetailBranchProfile,
    RetailCustomerBranch,
    RetailProduct,
    RetailSale,
    RetailSaleItem,
    RetailStockMovement,
)
from ..security.workspace_permissions import current_workspace_user, has_workspace_permission


retail_bp = Blueprint(
    "retail",
    __name__,
    url_prefix="/retail",
    template_folder="../templates/Retail",
    static_folder="../static/retail",
)

UNITS_OF_MEASURE = ["piece", "kg", "g", "litre", "ml", "box", "packet", "dozen", "metre"]
PAYMENT_METHODS = ["Cash", "M-PESA", "Other"]
EMPLOYEE_ROLES = ["Manager", "Cashier", "Stock Manager", "Supervisor", "Accountant"]
EMPLOYMENT_BASIS = ["Permanent", "Contract", "Casual", "Part-time", "Temporary", "Commission"]
PAYMENT_FREQUENCIES = ["Daily", "Weekly", "Biweekly", "Monthly"]

RETAIL_READ_CODES = (
    "retail.view",
    "retail.products.view",
    "retail.inventory.view",
    "retail.sales.view",
    "retail.pos.open",
    "retail.customers.view",
    "people.view",
)

PERMISSION_FLAGS = {
    "canViewRetail": "retail.view",
    "canViewProducts": "retail.products.view",
    "canViewInventory": "retail.inventory.view",
    "canCreateProducts": "retail.products.create",
    "canEditProducts": "retail.products.edit",
    "canAdjustStock": "retail.inventory.adjust",
    "canReceiveStock": "retail.inventory.receive",
    "canViewSales": "retail.sales.view",
    "canCreateSales": "retail.sales.create",
    "canOpenPos": "retail.pos.open",
    "canViewCustomers": "retail.customers.view",
    "canManageCustomers": "retail.customers.manage",
    "canViewEmployees": "people.view",
    "canCreateEmployees": "people.create",
    "canEditEmployees": "people.edit",
    "canViewAttendance": "people.view",
    "canManageAttendance": "people.edit",
    "canViewPayroll": "finance.view",
    "canEditPayroll": "finance.edit",
}


def _error(message, status):
    return jsonify({"error": message}), status


def _active_context():
    user = current_workspace_user()
    if not user or user.account_status != AccountStatus.ACTIVE:
        return None, _error("Authentication required", 401)
    organization = user.organization
    if not organization or organization.status != OrganizationStatus.ACTIVE:
        return None, _error("Organization is inactive", 403)
    module = Module.query.filter_by(name="Retail & Commerce").first()
    if not module or module.status != ModuleStatus.ACTIVE:
        return None, _error("Retail module is unavailable", 403)
    enrollment = OrganizationModule.query.filter(
        OrganizationModule.organization_id == user.organization_id,
        OrganizationModule.module_id == module.id,
        OrganizationModule.status.in_(
            (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
        ),
    ).first()
    if not enrollment or (enrollment.expires_at and enrollment.expires_at <= datetime.utcnow()):
        return None, _error("Retail is not enabled for this organization", 403)
    return (user, module), None


def _has_permission(user, branch, code):
    return has_workspace_permission(
        user,
        code,
        module_id=branch.module_id,
        resource_type="branch",
        resource_id=branch.id,
    )


def _branch_permissions(user, branch):
    flags = {key: _has_permission(user, branch, code) for key, code in PERMISSION_FLAGS.items()}
    flags.update({
        "canViewProductsTab": flags["canViewProducts"] or flags["canViewInventory"],
        "canUsePos": flags["canOpenPos"] and flags["canCreateSales"] and flags["canViewProducts"],
        "canCreateUnit": has_workspace_permission(
            user, "retail.units.create", module_id=branch.module_id,
        ),
        "canArchiveUnit": has_workspace_permission(
            user, "retail.units.archive", module_id=branch.module_id,
            resource_type="branch", resource_id=branch.id,
        ),
        "canDeleteUnit": has_workspace_permission(
            user, "retail.units.delete", module_id=branch.module_id,
            resource_type="branch", resource_id=branch.id,
        ),
        "canEditBranch": False,
        "canInviteUser": False,
        "canViewPayments": False,
    })
    return flags


def _can_read_branch(user, branch):
    return any(_has_permission(user, branch, code) for code in RETAIL_READ_CODES)


def _accessible_branches(user, module, *, is_active=True):
    query = Branch.query.filter_by(
        organization_id=user.organization_id,
        module_id=module.id,
    )
    if is_active is not None:
        query = query.filter(Branch.is_active.is_(is_active))
    branches = query.order_by(Branch.name.asc(), Branch.id.asc()).all()
    return [branch for branch in branches if _can_read_branch(user, branch)]


def _parse_id(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _get_branch(branch_id, user, module, *, is_active=True):
    numeric_id = _parse_id(branch_id)
    if numeric_id is None:
        return None
    query = Branch.query.filter_by(
        id=numeric_id,
        organization_id=user.organization_id,
        module_id=module.id,
    )
    if is_active is not None:
        query = query.filter(Branch.is_active.is_(is_active))
    return query.first()


def _authorize_branch(branch_id, codes, *, any_code=False):
    context, error = _active_context()
    if error:
        return None, error
    user, module = context
    branch = _get_branch(branch_id, user, module)
    if branch is None:
        return None, _error("Retail unit not found", 404)
    allowed = (
        any(_has_permission(user, branch, code) for code in codes)
        if any_code
        else all(_has_permission(user, branch, code) for code in codes)
    )
    if not allowed:
        return None, _error("You do not have permission for this retail unit", 403)
    return (user, module, branch), None


def _authorize_unit_lifecycle(unit_id, permission_code, *, is_active):
    context, error = _active_context()
    if error:
        return None, error
    user, module = context
    branch = _get_branch(unit_id, user, module, is_active=is_active)
    if branch is None:
        return None, _error("Retail unit not found", 404)
    if not has_workspace_permission(
        user,
        permission_code,
        module_id=module.id,
        resource_type="branch",
        resource_id=branch.id,
    ):
        return None, _error("You do not have permission to manage this retail unit", 403)
    return (user, module, branch), None


def _profile(branch):
    return RetailBranchProfile.query.filter_by(branch_id=branch.id).first()


def _branch_json(branch, user):
    profile = _profile(branch)
    data = {
        "id": branch.id,
        "name": branch.name,
        "location": (profile.location if profile else None) or branch.description or "",
        "address": profile.address if profile else "",
        "phone": profile.phone if profile else "",
        "business_type": profile.business_type if profile else "General",
        "latitude": profile.latitude if profile else None,
        "longitude": profile.longitude if profile else None,
        "status": "active" if branch.is_active else "inactive",
        "created_at": branch.created_at.isoformat() if branch.created_at else None,
        "permissions": _branch_permissions(user, branch),
    }
    return data


def _serialize_product(product, *, include_inventory=False, include_stock=False):
    data = {
        "id": product.id,
        "retail_unit_id": product.branch_id,
        "name": product.name,
        "category": product.category,
        "unit_of_measure": product.unit_of_measure,
        "selling_price": product.selling_price,
    }
    if include_inventory:
        data.update({
            "cost_price": product.cost_price,
            "stock_quantity": product.stock_quantity,
            "low_stock_threshold": product.low_stock_threshold,
        })
    elif include_stock:
        data["stock_quantity"] = product.stock_quantity
    return data


def _serialize_sale(sale):
    return {
        "id": sale.id,
        "retail_unit_id": sale.branch_id,
        "items": [
            {
                "product_id": item.product_id,
                "name": item.product_name,
                "quantity": item.quantity,
                "unit_price": item.unit_price,
                "total": item.total,
            }
            for item in sale.items
        ],
        "total_amount": sale.total_amount,
        "payment_method": sale.payment_method,
        "reference": sale.reference,
        "cashier_id": sale.cashier_employee_id,
        "timestamp": sale.timestamp.isoformat(),
    }


def _serialize_employee(employee, *, include_compensation=False):
    profile = employee.profile
    if profile and (
        profile.organization_id != employee.organization_id
        or profile.branch_id != employee.branch_id
        or (employee.branch and profile.module_id != employee.branch.module_id)
    ):
        profile = None
    result = {
        "id": employee.id,
        "retail_unit_id": employee.branch_id,
        "name": employee.full_name,
        "phone": employee.phone or "",
        "email": employee.email or "",
        "role": profile.domain_role_label if profile else "Employee",
        "employment_basis": profile.employment_type if profile else "",
        "start_date": profile.start_date.isoformat() if profile and profile.start_date else None,
        "has_login": bool(employee.user_id),
        "user_id": employee.user_id,
    }
    if include_compensation:
        result["payment_frequency"] = profile.payment_frequency if profile else ""
        result["payment_amount"] = profile.payment_amount if profile else employee.salary or 0
    return result


def _record_branch(model, record_id, user, module):
    """Resolve a manipulated record only through the current tenant/module."""
    numeric_id = _parse_id(record_id)
    if numeric_id is None:
        return None, None
    record = (
        model.query.join(Branch, model.branch_id == Branch.id)
        .filter(
            model.id == numeric_id,
            model.organization_id == user.organization_id,
            Branch.organization_id == user.organization_id,
            Branch.module_id == module.id,
            Branch.is_active.is_(True),
        )
        .first()
    )
    return record, record.branch if record else None


def _number(value, label, *, minimum=None):
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a number")
    if not math.isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"{label} must be at least {minimum}")
    return result


def _activity(branch, message):
    db.session.add(RetailActivity(
        organization_id=branch.organization_id,
        branch_id=branch.id,
        message=message[:255],
    ))


def _overview(user, branches):
    totals = {
        "units": len(branches),
        "employees": 0,
        "products": 0,
        "stock_value": 0,
        "sales_today": 0,
        "transactions_today": 0,
        "pending_employee_payments": 0,
        "customers": 0,
    }
    today_start = datetime.combine(date.today(), time.min)
    today_end = datetime.combine(date.today(), time.max)
    for branch in branches:
        permissions = _branch_permissions(user, branch)
        if permissions["canViewEmployees"]:
            totals["employees"] += Employee.query.filter_by(
                organization_id=branch.organization_id, branch_id=branch.id,
            ).count()
        if permissions["canViewProducts"] or permissions["canViewInventory"]:
            query = RetailProduct.query.filter_by(
                organization_id=branch.organization_id, branch_id=branch.id, is_active=True,
            )
            totals["products"] += query.count()
            if permissions["canViewInventory"]:
                totals["stock_value"] += db.session.query(
                    func.coalesce(func.sum(RetailProduct.stock_quantity * RetailProduct.cost_price), 0)
                ).filter_by(
                    organization_id=branch.organization_id, branch_id=branch.id, is_active=True,
                ).scalar() or 0
        if permissions["canViewSales"]:
            sales, count = db.session.query(
                func.coalesce(func.sum(RetailSale.total_amount), 0),
                func.count(RetailSale.id),
            ).filter(
                RetailSale.organization_id == branch.organization_id,
                RetailSale.branch_id == branch.id,
                RetailSale.timestamp >= today_start,
                RetailSale.timestamp <= today_end,
            ).one()
            totals["sales_today"] += float(sales)
            totals["transactions_today"] += count
        if permissions["canViewCustomers"]:
            totals["customers"] += RetailCustomerBranch.query.filter_by(
                organization_id=branch.organization_id, branch_id=branch.id,
            ).count()
    return totals


def _public_branch(branch_id):
    numeric_id = _parse_id(branch_id)
    if numeric_id is None:
        return None
    module = Module.query.filter_by(name="Retail & Commerce", status=ModuleStatus.ACTIVE).first()
    if module is None:
        return None
    branch = Branch.query.filter_by(
        id=numeric_id, module_id=module.id, is_active=True,
    ).first()
    if branch is None or branch.organization.status != OrganizationStatus.ACTIVE:
        return None
    profile = _profile(branch)
    if not profile or not profile.is_public:
        return None
    enrollment = OrganizationModule.query.filter(
        OrganizationModule.organization_id == branch.organization_id,
        OrganizationModule.module_id == module.id,
        OrganizationModule.status.in_(
            (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
        ),
    ).first()
    if not enrollment or (enrollment.expires_at and enrollment.expires_at <= datetime.utcnow()):
        return None
    return branch


@retail_bp.route("/", methods=["GET"])
def retail_page():
    context, error = _active_context()
    if error:
        return error
    user, module = context
    branches = _accessible_branches(user, module)
    if branches:
        branch_flags = [_branch_permissions(user, branch) for branch in branches]
        flags = {
            key: any(item.get(key, False) for item in branch_flags)
            for key in branch_flags[0]
        }
    else:
        flags = {key: False for key in PERMISSION_FLAGS}
        flags.update({
            "canViewProductsTab": False,
            "canUsePos": False,
            "canCreateUnit": has_workspace_permission(
                user, "retail.units.create", module_id=module.id,
            ),
            "canArchiveUnit": has_workspace_permission(
                user, "retail.units.archive", module_id=module.id,
            ),
            "canDeleteUnit": has_workspace_permission(
                user, "retail.units.delete", module_id=module.id,
            ),
            "canEditBranch": False,
            "canInviteUser": False,
            "canViewPayments": False,
        })
    return render_template("retail.html", retail_permissions=flags)


@retail_bp.route("/api/overview", methods=["GET"])
def api_overview():
    context, error = _active_context()
    if error:
        return error
    user, module = context
    if not has_workspace_permission(user, "analytics.view", module_id=module.id):
        return _error("You do not have permission to view retail analytics", 403)
    branches = _accessible_branches(user, module)
    return jsonify(_overview(user, branches))


@retail_bp.route("/api/units", methods=["GET"])
def api_list_units():
    context, error = _active_context()
    if error:
        return error
    user, module = context
    status = (request.args.get("status") or "active").strip().lower()
    if status not in {"active", "archived"}:
        return _error("Unit status must be active or archived", 400)
    branches = _accessible_branches(user, module, is_active=(status == "active"))
    if status == "archived":
        branches = [
            branch for branch in branches
            if _has_permission(user, branch, "retail.units.archive")
            or _has_permission(user, branch, "retail.units.delete")
        ]
    return jsonify([_branch_json(branch, user) for branch in branches])


@retail_bp.route("/api/units", methods=["POST"])
def api_create_unit():
    context, error = _active_context()
    if error:
        return error
    user, module = context
    if not has_workspace_permission(user, "retail.units.create", module_id=module.id):
        return _error("Creating retail units requires retail.units.create permission", 403)

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _error("Submit retail unit details as JSON", 400)

    raw_name = payload.get("name")
    raw_location = payload.get("location")
    if not isinstance(raw_name, str) or not isinstance(raw_location, str):
        return _error("Business name and selected location must be text", 400)
    name = raw_name.strip()
    location = raw_location.strip()
    if not name:
        return _error("Business or unit name is required", 400)
    if not location:
        return _error("Select a location on the map before saving", 400)
    if len(name) > 150 or len(location) > 200:
        return _error("Name or location is too long", 400)

    try:
        latitude = float(payload.get("latitude"))
        longitude = float(payload.get("longitude"))
        if (
            not math.isfinite(latitude)
            or not math.isfinite(longitude)
            or not -90 <= latitude <= 90
            or not -180 <= longitude <= 180
        ):
            raise ValueError
    except (TypeError, ValueError):
        return _error("Choose a valid location with latitude and longitude", 400)

    raw_address = payload.get("address")
    raw_phone = payload.get("phone")
    raw_business_type = payload.get("business_type")
    if any(
        value is not None and not isinstance(value, str)
        for value in (raw_address, raw_phone, raw_business_type)
    ):
        return _error("Address, phone, and business type must be text", 400)
    address = (raw_address or location).strip()
    phone = (raw_phone or "").strip()
    business_type = (raw_business_type or "General").strip()
    if len(address) > 255 or len(phone) > 30 or len(business_type) > 100:
        return _error("Address, phone, or business type is too long", 400)

    branch = Branch(
        organization_id=user.organization_id,
        module_id=module.id,
        name=name,
        description=location,
        is_active=True,
    )
    try:
        db.session.add(branch)
        db.session.flush()
        db.session.add(RetailBranchProfile(
            branch_id=branch.id,
            location=location,
            address=address,
            phone=phone or None,
            business_type=business_type or "General",
            latitude=latitude,
            longitude=longitude,
        ))
        _activity(branch, f"Retail unit {name} created")
        db.session.commit()
        return jsonify(_branch_json(branch, user)), 201
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to save the retail unit. Please try again", 500)


@retail_bp.route("/api/units/<unit_id>", methods=["GET"])
def api_get_unit(unit_id):
    authorized, error = _authorize_branch(unit_id, RETAIL_READ_CODES, any_code=True)
    if error:
        return error
    user, _, branch = authorized
    return jsonify(_branch_json(branch, user))


@retail_bp.route("/api/units/<unit_id>", methods=["PUT"])
def api_update_unit(unit_id):
    authorized, error = _authorize_branch(unit_id, RETAIL_READ_CODES, any_code=True)
    if error:
        return error
    return _error("Retail branch editing has no seeded permission and is disabled", 501)


@retail_bp.route("/api/units/<int:unit_id>/archive", methods=["POST"])
def api_archive_unit(unit_id):
    authorized, error = _authorize_unit_lifecycle(
        unit_id, "retail.units.archive", is_active=True,
    )
    if error:
        return error
    _, _, branch = authorized
    branch.is_active = False
    _activity(branch, f"Retail unit {branch.name} archived")
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to archive the retail unit. Please try again", 500)
    return jsonify({"id": branch.id, "status": "archived"})


@retail_bp.route("/api/units/<int:unit_id>/restore", methods=["POST"])
def api_restore_unit(unit_id):
    authorized, error = _authorize_unit_lifecycle(
        unit_id, "retail.units.archive", is_active=False,
    )
    if error:
        return error
    _, _, branch = authorized
    branch.is_active = True
    _activity(branch, f"Retail unit {branch.name} restored")
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to restore the retail unit. Please try again", 500)
    return jsonify({"id": branch.id, "status": "active"})


@retail_bp.route("/api/units/<int:unit_id>/permanent", methods=["DELETE"])
def api_permanently_delete_unit(unit_id):
    authorized, error = _authorize_unit_lifecycle(
        unit_id, "retail.units.delete", is_active=False,
    )
    if error:
        return error
    _, _, branch = authorized

    # Preserve retail financial, stock and employment history. A unit with
    # operational records can be archived, but not permanently erased.
    has_sales = RetailSale.query.filter_by(branch_id=branch.id).first() is not None
    has_stock_history = RetailStockMovement.query.filter_by(branch_id=branch.id).first() is not None
    has_employees = Employee.query.filter_by(
        organization_id=branch.organization_id,
        branch_id=branch.id,
    ).first() is not None
    if has_sales or has_stock_history or has_employees:
        return _error(
            "This unit has sales, stock, or employee records that must be retained. "
            "Keep it archived instead of permanently deleting it.",
            409,
        )

    try:
        RetailBranchProfile.query.filter_by(branch_id=branch.id).delete(synchronize_session=False)
        RetailActivity.query.filter_by(branch_id=branch.id).delete(synchronize_session=False)
        RetailCustomerBranch.query.filter_by(branch_id=branch.id).delete(synchronize_session=False)
        RetailProduct.query.filter_by(branch_id=branch.id).delete(synchronize_session=False)
        db.session.delete(branch)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to permanently delete the retail unit. Please try again", 500)
    return jsonify({"id": unit_id, "status": "deleted"})


@retail_bp.route("/api/units/<unit_id>/activity", methods=["GET"])
def api_unit_activity(unit_id):
    authorized, error = _authorize_branch(unit_id, ("retail.view",))
    if error:
        return error
    user, _, branch = authorized
    rows = RetailActivity.query.filter_by(
        organization_id=branch.organization_id, branch_id=branch.id,
    ).order_by(RetailActivity.created_at.desc(), RetailActivity.id.desc()).limit(10).all()
    return jsonify([
        {"id": row.id, "message": row.message, "timestamp": row.created_at.isoformat()}
        for row in rows
    ])


@retail_bp.route("/api/users/invite", methods=["POST"])
def api_invite_user():
    context, error = _active_context()
    if error:
        return error
    user, module = context
    data = request.get_json(silent=True) or {}
    branch = _get_branch(data.get("retail_unit_id"), user, module)
    if branch is None:
        return _error("Retail unit not found", 404)
    if not _can_read_branch(user, branch):
        return _error("You do not have permission for this retail unit", 403)
    return _error("Retail invitations are not implemented; use organization user management", 501)


@retail_bp.route("/api/units/<unit_id>/products", methods=["GET"])
def api_list_products(unit_id):
    authorized, error = _authorize_branch(
        unit_id, ("retail.products.view", "retail.inventory.view"), any_code=True,
    )
    if error:
        return error
    user, _, branch = authorized
    rows = RetailProduct.query.filter_by(
        organization_id=branch.organization_id,
        branch_id=branch.id,
        is_active=True,
    ).order_by(RetailProduct.name.asc()).all()
    return jsonify([
        _serialize_product(row, include_inventory=_has_permission(user, branch, "retail.inventory.view"))
        for row in rows
    ])


@retail_bp.route("/api/units/<unit_id>/products", methods=["POST"])
def api_create_product(unit_id):
    authorized, error = _authorize_branch(unit_id, ("retail.products.create",))
    if error:
        return error
    user, _, branch = authorized
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return _error("Product name is required", 400)
    unit = data.get("unit_of_measure", "piece")
    if unit not in UNITS_OF_MEASURE:
        return _error("Invalid unit of measure", 400)
    try:
        selling = _number(data.get("selling_price", 0), "Selling price", minimum=0)
        cost = _number(data.get("cost_price", 0), "Cost price", minimum=0)
        quantity = _number(data.get("stock_quantity", 0), "Stock quantity", minimum=0)
        threshold = _number(data.get("low_stock_threshold", 5), "Low stock threshold", minimum=0)
    except ValueError as exc:
        return _error(str(exc), 400)
    if quantity and not _has_permission(user, branch, "retail.inventory.receive"):
        return _error("Receiving initial stock requires retail.inventory.receive", 403)
    product = RetailProduct(
        organization_id=branch.organization_id,
        branch_id=branch.id,
        name=name[:150],
        category=(data.get("category") or "General")[:100],
        unit_of_measure=unit,
        selling_price=selling,
        cost_price=cost,
        stock_quantity=quantity,
        low_stock_threshold=threshold,
    )
    try:
        db.session.add(product)
        db.session.flush()
        if quantity:
            db.session.add(RetailStockMovement(
                organization_id=branch.organization_id,
                branch_id=branch.id,
                product_id=product.id,
                movement_type="receive",
                quantity_change=quantity,
                note="Opening stock",
            ))
        _activity(branch, f"{product.name} added to catalog")
        db.session.commit()
        return jsonify(_serialize_product(
            product,
            include_inventory=_has_permission(user, branch, "retail.inventory.view"),
            include_stock=bool(quantity),
        )), 201
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to create product", 500)


@retail_bp.route("/api/products/<product_id>", methods=["PUT"])
def api_update_product(product_id):
    context, error = _active_context()
    if error:
        return error
    user, module = context
    product, branch = _record_branch(RetailProduct, product_id, user, module)
    if product is None or not product.is_active:
        return _error("Product not found", 404)
    data = request.get_json(silent=True) or {}
    fields = {"name", "category", "unit_of_measure", "selling_price", "cost_price", "low_stock_threshold"}
    changed = fields.intersection(data)
    has_stock_change = "stock_adjustment" in data
    if "stock_quantity" in data:
        return _error("Use stock_adjustment; stock quantity cannot be overwritten", 400)
    if not changed and not has_stock_change:
        return _error("No supported product changes supplied", 400)
    if changed and not _has_permission(user, branch, "retail.products.edit"):
        return _error("Product edits require retail.products.edit", 403)
    normalized = {}
    try:
        for field in changed:
            value = data[field]
            if field == "unit_of_measure":
                if value not in UNITS_OF_MEASURE:
                    return _error("Invalid unit of measure", 400)
            elif field in {"selling_price", "cost_price", "low_stock_threshold"}:
                value = _number(value, field.replace("_", " ").title(), minimum=0)
            elif field in {"name", "category"}:
                value = (value or "").strip()
                if not value:
                    return _error(f"{field.title()} is required", 400)
                value = value[:150 if field == "name" else 100]
            normalized[field] = value
        change = None
        if has_stock_change:
            change = _number(data.get("stock_adjustment"), "Stock adjustment")
            code = "retail.inventory.receive" if change > 0 else "retail.inventory.adjust"
            if not _has_permission(user, branch, code):
                return _error(f"Stock changes require {code}", 403)
            if change == 0 or product.stock_quantity + change < 0:
                return _error("Stock adjustment must be non-zero and cannot make stock negative", 400)
        for field, value in normalized.items():
            setattr(product, field, value)
        if change is not None:
            product.stock_quantity += change
            db.session.add(RetailStockMovement(
                organization_id=branch.organization_id,
                branch_id=branch.id,
                product_id=product.id,
                movement_type="receive" if change > 0 else "adjustment",
                quantity_change=change,
                note=(data.get("note") or "Manual adjustment")[:255],
            ))
            _activity(branch, f"Stock adjusted for {product.name} ({change:+g})")
        db.session.commit()
        return jsonify(_serialize_product(
            product,
            include_inventory=_has_permission(user, branch, "retail.inventory.view"),
        ))
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to update product", 500)


@retail_bp.route("/api/products/<product_id>/stock-movements", methods=["GET"])
def api_product_stock_movements(product_id):
    context, error = _active_context()
    if error:
        return error
    user, module = context
    product, branch = _record_branch(RetailProduct, product_id, user, module)
    if product is None:
        return _error("Product not found", 404)
    if not _has_permission(user, branch, "retail.inventory.view"):
        return _error("Inventory access requires retail.inventory.view", 403)
    rows = RetailStockMovement.query.filter_by(
        organization_id=branch.organization_id, branch_id=branch.id, product_id=product.id,
    ).order_by(RetailStockMovement.created_at.desc(), RetailStockMovement.id.desc()).all()
    return jsonify([
        {
            "id": row.id,
            "product_id": row.product_id,
            "retail_unit_id": row.branch_id,
            "type": row.movement_type,
            "change": row.quantity_change,
            "note": row.note,
            "timestamp": row.created_at.isoformat(),
        }
        for row in rows
    ])


@retail_bp.route("/api/units/<unit_id>/pos/products", methods=["GET"])
def api_pos_products(unit_id):
    authorized, error = _authorize_branch(
        unit_id, ("retail.products.view", "retail.pos.open"),
    )
    if error:
        return error
    user, _, branch = authorized
    search = (request.args.get("search") or "").strip()
    query = RetailProduct.query.filter_by(
        organization_id=branch.organization_id,
        branch_id=branch.id,
        is_active=True,
    )
    if search:
        query = query.filter(RetailProduct.name.ilike(f"%{search[:100]}%"))
    return jsonify([
        _serialize_product(
            row, include_stock=_has_permission(user, branch, "retail.inventory.view")
        )
        for row in query.order_by(RetailProduct.name.asc()).all()
    ])


@retail_bp.route("/api/units/<unit_id>/sales", methods=["GET"])
def api_list_sales(unit_id):
    authorized, error = _authorize_branch(unit_id, ("retail.sales.view",))
    if error:
        return error
    _, _, branch = authorized
    rows = RetailSale.query.filter_by(
        organization_id=branch.organization_id, branch_id=branch.id,
    ).order_by(RetailSale.timestamp.desc(), RetailSale.id.desc()).all()
    return jsonify([_serialize_sale(row) for row in rows])


@retail_bp.route("/api/units/<unit_id>/sales", methods=["POST"])
def api_create_sale(unit_id):
    authorized, error = _authorize_branch(
        unit_id, ("retail.sales.create", "retail.pos.open"),
    )
    if error:
        return error
    user, _, branch = authorized
    data = request.get_json(silent=True) or {}
    items = data.get("items")
    payment_method = data.get("payment_method", "Cash")
    if not isinstance(items, list) or not items:
        return _error("At least one item is required", 400)
    if payment_method not in PAYMENT_METHODS:
        return _error("Invalid payment method", 400)
    cashier_id = _parse_id(data.get("cashier_id")) if data.get("cashier_id") else None
    if data.get("cashier_id") and not Employee.query.filter_by(
        id=cashier_id, organization_id=user.organization_id, branch_id=branch.id,
    ).first():
        return _error("Cashier was not found in this retail unit", 400)
    customer_id = _parse_id(data.get("customer_id")) if data.get("customer_id") else None
    if data.get("customer_id"):
        customer_link = RetailCustomerBranch.query.join(
            RetailCustomer, RetailCustomerBranch.customer_id == RetailCustomer.id,
        ).filter(
            RetailCustomerBranch.organization_id == branch.organization_id,
            RetailCustomerBranch.branch_id == branch.id,
            RetailCustomer.id == customer_id,
            RetailCustomer.organization_id == branch.organization_id,
            RetailCustomer.status == "Active",
        ).first()
        if customer_link is None:
            return _error("Customer was not found in this retail unit", 400)
    sale_items = []
    requested_quantities = {}
    total = 0.0
    try:
        for item in items:
            if not isinstance(item, dict):
                return _error("Invalid sale item", 400)
            product_id = _parse_id(item.get("product_id"))
            product = RetailProduct.query.filter_by(
                id=product_id,
                organization_id=branch.organization_id,
                branch_id=branch.id,
                is_active=True,
            ).with_for_update().first()
            if not product:
                return _error(f"Invalid product in sale: {item.get('product_id')}", 400)
            quantity = _number(item.get("quantity", 0), f"Quantity for {product.name}", minimum=0)
            total_requested = requested_quantities.get(product.id, 0) + quantity
            if quantity <= 0 or total_requested > product.stock_quantity:
                return _error(f"Invalid or insufficient quantity for {product.name}", 400)
            requested_quantities[product.id] = total_requested
            line_total = round(quantity * product.selling_price, 2)
            sale_items.append((product, quantity, line_total))
            total += line_total
        products_by_id = {product.id: product for product, _, _ in sale_items}
        for product_id, quantity in requested_quantities.items():
            products_by_id[product_id].stock_quantity -= quantity
        sale = RetailSale(
            organization_id=branch.organization_id,
            branch_id=branch.id,
            reference=f"SALE-{uuid.uuid4().hex[:8].upper()}",
            total_amount=round(total, 2),
            payment_method=payment_method,
            cashier_employee_id=cashier_id,
            customer_id=customer_id,
        )
        db.session.add(sale)
        db.session.flush()
        for product, quantity, line_total in sale_items:
            db.session.add(RetailSaleItem(
                organization_id=branch.organization_id,
                branch_id=branch.id,
                sale_id=sale.id,
                product_id=product.id,
                product_name=product.name,
                quantity=quantity,
                unit_price=product.selling_price,
                total=line_total,
            ))
            db.session.add(RetailStockMovement(
                organization_id=branch.organization_id,
                branch_id=branch.id,
                product_id=product.id,
                movement_type="sale",
                quantity_change=-quantity,
                note=f"POS sale {sale.reference}",
            ))
        _activity(branch, f"Sale completed: {sale.reference} (KSh {sale.total_amount:,.0f})")
        db.session.commit()
        return jsonify(_serialize_sale(sale)), 201
    except ValueError as exc:
        db.session.rollback()
        return _error(str(exc), 400)
    except (SQLAlchemyError, IntegrityError):
        db.session.rollback()
        return _error("Unable to complete sale", 500)


@retail_bp.route("/api/sales/<sale_id>", methods=["GET"])
def api_get_sale(sale_id):
    context, error = _active_context()
    if error:
        return error
    user, module = context
    sale, branch = _record_branch(RetailSale, sale_id, user, module)
    if sale is None:
        return _error("Sale not found", 404)
    if not _has_permission(user, branch, "retail.sales.view"):
        return _error("Sales access requires retail.sales.view", 403)
    return jsonify(_serialize_sale(sale))


@retail_bp.route("/api/units/<unit_id>/customers", methods=["GET"])
def api_list_customers(unit_id):
    authorized, error = _authorize_branch(unit_id, ("retail.customers.view",))
    if error:
        return error
    _, _, branch = authorized
    rows = (
        db.session.query(RetailCustomer)
        .join(RetailCustomerBranch, RetailCustomerBranch.customer_id == RetailCustomer.id)
        .filter(
            RetailCustomer.organization_id == branch.organization_id,
            RetailCustomerBranch.organization_id == branch.organization_id,
            RetailCustomerBranch.branch_id == branch.id,
        )
        .order_by(RetailCustomer.name.asc())
        .all()
    )
    sales_by_customer = dict(
        db.session.query(RetailSale.customer_id, func.coalesce(func.sum(RetailSale.total_amount), 0))
        .filter(
            RetailSale.organization_id == branch.organization_id,
            RetailSale.branch_id == branch.id,
            RetailSale.customer_id.isnot(None),
        )
        .group_by(RetailSale.customer_id)
        .all()
    )
    last_visits = dict(
        db.session.query(RetailSale.customer_id, func.max(RetailSale.timestamp))
        .filter(
            RetailSale.organization_id == branch.organization_id,
            RetailSale.branch_id == branch.id,
            RetailSale.customer_id.isnot(None),
        )
        .group_by(RetailSale.customer_id)
        .all()
    )
    return jsonify([
        {
            "id": row.id,
            "retail_unit_id": branch.id,
            "name": row.name,
            "phone": row.phone or "",
            "total_spent": float(sales_by_customer.get(row.id, 0)),
            "last_visit": last_visits[row.id].isoformat() if row.id in last_visits else None,
        }
        for row in rows
    ])


@retail_bp.route("/api/units/<unit_id>/customers", methods=["POST"])
def api_create_customer(unit_id):
    authorized, error = _authorize_branch(unit_id, ("retail.customers.manage",))
    if error:
        return error
    _, _, branch = authorized
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    if not name:
        return _error("Customer name is required", 400)
    customer = RetailCustomer(
        organization_id=branch.organization_id,
        customer_number=f"RET-{uuid.uuid4().hex[:10].upper()}",
        name=name[:150],
        phone=(data.get("phone") or "")[:20] or None,
        status="Active",
    )
    try:
        db.session.add(customer)
        db.session.flush()
        db.session.add(RetailCustomerBranch(
            organization_id=branch.organization_id,
            branch_id=branch.id,
            customer_id=customer.id,
        ))
        _activity(branch, f"Customer {customer.name} added")
        db.session.commit()
        return jsonify({
            "id": customer.id,
            "retail_unit_id": branch.id,
            "name": customer.name,
            "phone": customer.phone or "",
            "total_spent": 0,
            "last_visit": None,
        }), 201
    except IntegrityError:
        db.session.rollback()
        return _error("Unable to create customer", 409)
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to create customer", 500)


@retail_bp.route("/api/units/<unit_id>/employees", methods=["GET"])
def api_list_employees(unit_id):
    authorized, error = _authorize_branch(unit_id, ("people.view",))
    if error:
        return error
    user, _, branch = authorized
    rows = Employee.query.filter_by(
        organization_id=branch.organization_id, branch_id=branch.id,
    ).order_by(Employee.full_name.asc()).all()
    return jsonify([
        _serialize_employee(
            row, include_compensation=_has_permission(user, branch, "finance.view")
        )
        for row in rows
    ])


@retail_bp.route("/api/units/<unit_id>/employees", methods=["POST"])
def api_create_employee(unit_id):
    authorized, error = _authorize_branch(unit_id, ("people.create",))
    if error:
        return error
    user, module, branch = authorized
    data = request.get_json(silent=True) or {}
    can_edit_payroll = _has_permission(user, branch, "finance.edit")
    if not can_edit_payroll and {"payment_amount", "payment_frequency"}.intersection(data):
        return _error("Compensation changes require finance.edit", 403)
    name = (data.get("name") or "").strip()
    if not name:
        return _error("Employee name is required", 400)
    role = data.get("role", "Cashier")
    basis = data.get("employment_basis", "Permanent")
    frequency = data.get("payment_frequency", "Monthly")
    if role not in EMPLOYEE_ROLES or basis not in EMPLOYMENT_BASIS or frequency not in PAYMENT_FREQUENCIES:
        return _error("Invalid employee role or employment details", 400)
    try:
        amount = _number(data.get("payment_amount", 0), "Payment amount", minimum=0)
        start_date = date.fromisoformat(data.get("start_date") or date.today().isoformat())
    except (ValueError, TypeError):
        return _error("Invalid payment amount or start date", 400)
    employee = Employee(
        organization_id=branch.organization_id,
        branch_id=branch.id,
        full_name=name[:120],
        phone=(data.get("phone") or "")[:20] or None,
        email=(data.get("email") or "")[:120] or None,
        salary=amount,
        employment_status="Active",
        can_login=False,
    )
    try:
        db.session.add(employee)
        db.session.flush()
        profile = EmployeeProfile(
            employee_id=employee.id,
            organization_id=branch.organization_id,
            module_id=module.id,
            branch_id=branch.id,
            identifier=f"RET-{employee.id}-{uuid.uuid4().hex[:6].upper()}",
            organization_role_label="Employee",
            domain_role_label=role,
            employment_type=basis,
            start_date=start_date,
            payment_amount=amount,
            payment_frequency=frequency,
            status="active",
        )
        db.session.add(profile)
        _activity(branch, f"{employee.full_name} enrolled as {role}")
        db.session.commit()
        return jsonify(_serialize_employee(
            employee, include_compensation=_has_permission(user, branch, "finance.view")
        )), 201
    except IntegrityError:
        db.session.rollback()
        return _error("Unable to create employee", 409)
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to create employee", 500)


@retail_bp.route("/api/employees/<employee_id>", methods=["PUT"])
def api_update_employee(employee_id):
    context, error = _active_context()
    if error:
        return error
    user, module = context
    numeric_id = _parse_id(employee_id)
    employee = Employee.query.join(
        Branch, Employee.branch_id == Branch.id
    ).filter(
        Employee.id == numeric_id,
        Employee.organization_id == user.organization_id,
        Branch.organization_id == user.organization_id,
        Branch.module_id == module.id,
        Branch.is_active.is_(True),
    ).first() if numeric_id is not None else None
    if employee is None:
        return _error("Employee not found", 404)
    branch = employee.branch
    if not _has_permission(user, branch, "people.edit"):
        return _error("Employee edits require people.edit", 403)
    data = request.get_json(silent=True) or {}
    can_edit_payroll = _has_permission(user, branch, "finance.edit")
    if not can_edit_payroll and {"payment_amount", "payment_frequency"}.intersection(data):
        return _error("Compensation changes require finance.edit", 403)
    profile = employee.profile
    if profile and (
        profile.organization_id != employee.organization_id
        or profile.branch_id != employee.branch_id
        or profile.module_id != module.id
    ):
        return _error("Employee profile is not owned by this retail branch", 409)
    if profile is None:
        profile = EmployeeProfile(
            employee_id=employee.id,
            organization_id=employee.organization_id,
            module_id=module.id,
            branch_id=branch.id,
            identifier=f"RET-{employee.id}-{uuid.uuid4().hex[:6].upper()}",
            organization_role_label="Employee",
            domain_role_label="Employee",
        )
        db.session.add(profile)
    if "name" in data:
        employee.full_name = (data["name"] or "").strip()[:120]
        if not employee.full_name:
            return _error("Employee name is required", 400)
    if "phone" in data:
        employee.phone = (data["phone"] or "")[:20] or None
    if "email" in data:
        employee.email = (data["email"] or "")[:120] or None
    if "role" in data:
        if data["role"] not in EMPLOYEE_ROLES:
            return _error("Invalid employee role", 400)
        profile.domain_role_label = data["role"]
    if "employment_basis" in data:
        if data["employment_basis"] not in EMPLOYMENT_BASIS:
            return _error("Invalid employment basis", 400)
        profile.employment_type = data["employment_basis"]
    if "payment_frequency" in data:
        if data["payment_frequency"] not in PAYMENT_FREQUENCIES:
            return _error("Invalid payment frequency", 400)
        profile.payment_frequency = data["payment_frequency"]
    if "payment_amount" in data:
        try:
            profile.payment_amount = _number(data["payment_amount"], "Payment amount", minimum=0)
        except ValueError as exc:
            return _error(str(exc), 400)
        employee.salary = profile.payment_amount
    try:
        _activity(branch, f"{employee.full_name} details updated")
        db.session.commit()
        return jsonify(_serialize_employee(
            employee, include_compensation=_has_permission(user, branch, "finance.view")
        ))
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to update employee", 500)


@retail_bp.route("/api/units/<unit_id>/attendance", methods=["GET"])
def api_list_attendance(unit_id):
    authorized, error = _authorize_branch(unit_id, ("people.view",))
    if error:
        return error
    _, _, branch = authorized
    try:
        day = date.fromisoformat(request.args.get("date", date.today().isoformat()))
    except ValueError:
        return _error("Invalid attendance date", 400)
    rows = EmployeeAttendance.query.join(
        Employee, EmployeeAttendance.employee_id == Employee.id
    ).filter(
        EmployeeAttendance.organization_id == branch.organization_id,
        EmployeeAttendance.attendance_date == day,
        Employee.organization_id == branch.organization_id,
        Employee.branch_id == branch.id,
    ).order_by(Employee.full_name.asc()).all()
    return jsonify([
        {
            "id": row.id,
            "retail_unit_id": branch.id,
            "employee_id": row.employee_id,
            "employee_name": row.employee.full_name,
            "date": row.attendance_date.isoformat(),
            "status": row.status,
            "clock_in": row.created_at.strftime("%H:%M") if row.status in ("present", "completed") else None,
            "clock_out": row.updated_at.strftime("%H:%M") if row.status == "completed" else None,
        }
        for row in rows
    ])


def _clock_employee(unit_id, employee_id, clock_out=False):
    authorized, error = _authorize_branch(unit_id, ("people.edit",))
    if error:
        return error
    user, _, branch = authorized
    numeric_id = _parse_id(employee_id)
    employee = Employee.query.filter_by(
        id=numeric_id, organization_id=user.organization_id, branch_id=branch.id,
    ).first() if numeric_id is not None else None
    if employee is None:
        return _error("Employee not found in this retail unit", 404)
    today = date.today()
    record = EmployeeAttendance.query.filter_by(
        organization_id=branch.organization_id,
        employee_id=employee.id,
        attendance_date=today,
    ).first()
    if clock_out:
        if record is None or record.status != "present":
            return _error("No active clock-in found for today", 404)
        record.status = "completed"
        record.updated_at = datetime.utcnow()
        record.hours_worked = max(
            0.0, round((record.updated_at - record.created_at).total_seconds() / 3600, 2)
        )
        message = f"{employee.full_name} clocked out"
    else:
        if record is not None:
            return _error("Employee is already clocked in for today", 409)
        record = EmployeeAttendance(
            organization_id=branch.organization_id,
            employee_id=employee.id,
            attendance_date=today,
            status="present",
            marked_by_user_id=user.id,
        )
        db.session.add(record)
        message = f"{employee.full_name} clocked in"
    try:
        _activity(branch, message)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _error("Attendance was already recorded", 409)
    except SQLAlchemyError:
        db.session.rollback()
        return _error("Unable to record attendance", 500)
    return jsonify({
        "id": record.id,
        "retail_unit_id": branch.id,
        "employee_id": employee.id,
        "employee_name": employee.full_name,
        "date": record.attendance_date.isoformat(),
        "status": record.status,
        "clock_in": record.created_at.strftime("%H:%M"),
        "clock_out": record.updated_at.strftime("%H:%M") if record.status == "completed" else None,
    })


@retail_bp.route("/api/units/<unit_id>/attendance/clock-in", methods=["POST"])
def api_clock_in(unit_id):
    data = request.get_json(silent=True) or {}
    return _clock_employee(unit_id, data.get("employee_id"))


@retail_bp.route("/api/units/<unit_id>/attendance/clock-out", methods=["POST"])
def api_clock_out(unit_id):
    data = request.get_json(silent=True) or {}
    return _clock_employee(unit_id, data.get("employee_id"), clock_out=True)


def _unsupported_payment():
    return _error("Retail payment processing is not configured; no payment state was changed", 501)


@retail_bp.route("/api/units/<unit_id>/payments", methods=["GET"])
def api_list_payments(unit_id):
    # No payment table/provider is configured. Do not expose fake records.
    _, error = _authorize_branch(unit_id, RETAIL_READ_CODES, any_code=True)
    if error:
        return error
    return _unsupported_payment()


@retail_bp.route("/api/payments/stk-push", methods=["POST"])
def api_payments_stk_push():
    context, error = _active_context()
    if error:
        return error
    user, module = context
    data = request.get_json(silent=True) or {}
    if data.get("retail_unit_id") is not None:
        branch = _get_branch(data.get("retail_unit_id"), user, module)
        if branch is None:
            return _error("Retail unit not found", 404)
        if not _can_read_branch(user, branch):
            return _error("You do not have permission for this retail unit", 403)
    return _unsupported_payment()


@retail_bp.route("/api/payments/callback", methods=["POST"])
def api_payments_callback():
    # Public callbacks are intentionally non-mutating until provider
    # authentication and signature verification are configured.
    return _unsupported_payment()


@retail_bp.route("/api/payments/<payment_id>", methods=["GET"])
def api_get_payment(payment_id):
    _, error = _active_context()
    if error:
        return error
    return _unsupported_payment()


@retail_bp.route("/api/units/<unit_id>/employee-payments", methods=["GET"])
def api_list_employee_payments(unit_id):
    _, error = _authorize_branch(unit_id, RETAIL_READ_CODES, any_code=True)
    if error:
        return error
    return _unsupported_payment()


@retail_bp.route("/api/employee-payments/<employee_id>/initiate", methods=["POST"])
def api_initiate_employee_payment(employee_id):
    context, error = _active_context()
    if error:
        return error
    user, module = context
    employee_id = _parse_id(employee_id)
    employee = Employee.query.join(
        Branch, Employee.branch_id == Branch.id
    ).filter(
        Employee.id == employee_id,
        Employee.organization_id == user.organization_id,
        Branch.organization_id == user.organization_id,
        Branch.module_id == module.id,
        Branch.is_active.is_(True),
    ).first() if employee_id is not None else None
    if employee is None:
        return _error("Employee not found", 404)
    if not _has_permission(user, employee.branch, "people.view"):
        return _error("Employee access requires people.view", 403)
    return _unsupported_payment()


@retail_bp.route("/api/employee-payments/<payment_id>/callback", methods=["POST"])
def api_employee_payment_callback(payment_id):
    # No unauthenticated callback can create or mutate payment status.
    return _unsupported_payment()


def _haversine_km(lat1, lon1, lat2, lon2):
    from math import atan2, cos, radians, sin, sqrt

    earth_radius_km = 6371.0
    delta_lat = radians(lat2 - lat1)
    delta_lon = radians(lon2 - lon1)
    component = (
        sin(delta_lat / 2) ** 2
        + cos(radians(lat1)) * cos(radians(lat2)) * sin(delta_lon / 2) ** 2
    )
    component = min(1.0, max(0.0, component))
    return 2 * earth_radius_km * atan2(sqrt(component), sqrt(1 - component))


def _public_unit_json(branch):
    profile = _profile(branch)
    return {
        "id": branch.id,
        "name": branch.name,
        "location": (profile.location if profile else None) or "",
        "business_type": profile.business_type if profile else "General",
        "latitude": profile.latitude if profile else None,
        "longitude": profile.longitude if profile else None,
    }


def _serialize_public_product(product, branch, distance=None):
    profile = _profile(branch)
    data = {
        "retail_unit_id": branch.id,
        "business_name": branch.name,
        "product": product.name,
        "unit_of_measure": product.unit_of_measure,
        "price": product.selling_price,
        "latitude": profile.latitude if profile else None,
        "longitude": profile.longitude if profile else None,
    }
    if distance is not None:
        data["distance_km"] = round(distance, 2)
    return data


@retail_bp.route("/api/nearby", methods=["GET"])
def api_nearby():
    try:
        latitude = float(request.args.get("latitude", -1.286389))
        longitude = float(request.args.get("longitude", 36.817223))
        radius = float(request.args.get("radius", 5))
    except ValueError:
        return _error("latitude, longitude, and radius must be numeric", 400)
    if (
        not math.isfinite(latitude) or not -90 <= latitude <= 90
        or not math.isfinite(longitude) or not -180 <= longitude <= 180
        or not math.isfinite(radius) or not 0 <= radius <= 100
    ):
        return _error("Invalid location or radius", 400)
    module = Module.query.filter_by(name="Retail & Commerce", status=ModuleStatus.ACTIVE).first()
    if module is None:
        return jsonify([])
    search = (request.args.get("search") or "").strip().casefold()
    branches = Branch.query.filter_by(module_id=module.id, is_active=True).all()
    results = []
    for branch in branches:
        public_branch = _public_branch(branch.id)
        profile = _profile(branch)
        if not public_branch or not profile or profile.latitude is None or profile.longitude is None:
            continue
        if (
            not math.isfinite(profile.latitude) or not -90 <= profile.latitude <= 90
            or not math.isfinite(profile.longitude) or not -180 <= profile.longitude <= 180
        ):
            continue
        distance = _haversine_km(latitude, longitude, profile.latitude, profile.longitude)
        if distance > radius:
            continue
        products = RetailProduct.query.filter_by(
            organization_id=branch.organization_id, branch_id=branch.id, is_active=True,
        )
        if search:
            products = products.filter(RetailProduct.name.ilike(f"%{search[:100]}%"))
        results.extend(
            _serialize_public_product(product, branch, distance)
            for product in products.order_by(RetailProduct.name.asc()).all()
        )
    return jsonify(sorted(results, key=lambda row: row["distance_km"]))


@retail_bp.route("/api/public/units/<unit_id>", methods=["GET"])
def api_public_unit(unit_id):
    branch = _public_branch(unit_id)
    if branch is None:
        return _error("Retail unit not found", 404)
    return jsonify(_public_unit_json(branch))


@retail_bp.route("/api/public/units/<unit_id>/products", methods=["GET"])
def api_public_unit_products(unit_id):
    branch = _public_branch(unit_id)
    if branch is None:
        return _error("Retail unit not found", 404)
    products = RetailProduct.query.filter_by(
        organization_id=branch.organization_id,
        branch_id=branch.id,
        is_active=True,
    ).order_by(RetailProduct.name.asc()).all()
    return jsonify([_serialize_public_product(product, branch) for product in products])
