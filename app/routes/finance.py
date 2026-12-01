from datetime import date, datetime
import math
import re

from flask import Blueprint, g, jsonify, redirect, render_template, request, session, url_for

from ..models import db
from ..models.core.branches import Branch
from ..models.core.employee_payment import EmployeePayment
from ..models.core.employee_profile import EmployeeProfile
from ..models.core.finance_transaction import FinanceTransaction
from ..models.core.modules import Module
from ..models.core.organization_modules import OrganizationModule
from ..models.core.organizations import ManagementScope, Organization
from ..models.core.suppliers import Supplier
from ..models.core.users import User
from ..security.workspace_permissions import (
    account_accessible_module_ids,
    has_workspace_permission,
    is_initial_workspace_owner,
    single_account_module_id,
)
from ..models.modules.construction.procurement import ConstructionProcurementRecord
from ..models.modules.construction.projects import ConstructionRecord, ConstructionSite
from ..models.modules.property.leases import PropertyLease
from ..models.modules.property.properties import Property
from ..models.modules.property.property_expenses import PropertyExpense
from ..models.modules.property.rent_payments import PropertyRentPayment


finance_bp = Blueprint("finance", __name__)

_ACTIVE_SUBSCRIPTIONS = {"active", "trial"}
_COMPLETED_STATUSES = {"completed", "recorded"}
_PENDING_STATUSES = {"pending", "draft", "committed", "sent", "partially delivered"}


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


def _org_modules(organization, user=None):
    links = (
        OrganizationModule.query
        .filter_by(organization_id=organization.id)
        .order_by(OrganizationModule.id)
        .all()
    )
    modules = []
    for link in links:
        if str(_enum_value(link.status)).lower() not in _ACTIVE_SUBSCRIPTIONS:
            continue
        module = link.module or Module.query.get(link.module_id)
        if module is None:
            continue
        modules.append({
            "id": module.id,
            "name": module.name,
            "domain": _domain_for_name(module.name),
            "settings": link.settings or {},
        })
    user = user or getattr(g, "finance_user", None)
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
    if str(_enum_value(organization.management_scope)) == ManagementScope.SINGLE_DOMAIN.value and modules:
        modules = modules[:1]
    return modules


def _module_units(organization_id, module):
    if module["domain"] == "construction":
        rows = (
            ConstructionSite.query
            .filter_by(organization_id=organization_id)
            .filter(ConstructionSite.archived_at.is_(None))
            .order_by(ConstructionSite.name)
            .all()
        )
        return [{"id": str(row.id), "name": row.name} for row in rows]
    if module["domain"] == "property":
        rows = (
            Property.query
            .filter_by(organization_id=organization_id)
            .filter(Property.archived_at.is_(None), Property.is_active.is_(True))
            .order_by(Property.name)
            .all()
        )
        return [{"id": str(row.id), "name": row.name} for row in rows]
    rows = (
        Branch.query
        .filter_by(
            organization_id=organization_id,
            module_id=module["id"],
            is_active=True,
        )
        .order_by(Branch.name)
        .all()
    )
    return [{"id": str(row.id), "name": row.name} for row in rows]


def _finance_context(organization):
    modules = _org_modules(organization)
    for module in modules:
        module["units"] = _module_units(organization.id, module)
        module.pop("settings", None)
    return modules


def _organization_currency(organization, modules):
    for module in _org_modules(organization):
        currency = (module.get("settings") or {}).get("currency")
        if isinstance(currency, str) and re.fullmatch(r"[A-Z]{3}", currency.upper()):
            return currency.upper()
    return "KES"


def _module_lookup(organization):
    return {str(module["id"]): module for module in _finance_context(organization)}


def _module_id_for_domain(modules, domain):
    return next(
        (module["id"] for module in modules.values() if module["domain"] == domain),
        None,
    )


def _parse_date(value, fallback=None):
    if not value:
        return fallback
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return fallback


def _number(value):
    try:
        amount = float(value or 0)
    except (TypeError, ValueError):
        return 0.0
    return amount if math.isfinite(amount) else 0.0


def _transaction(
    *,
    transaction_id,
    transaction_type,
    category,
    description,
    amount,
    module,
    unit_id="",
    unit_name="Organization-wide",
    source="",
    destination="",
    method="",
    status="Completed",
    transaction_date=None,
    origin="",
    approvable=False,
):
    return {
        "id": str(transaction_id),
        "type": transaction_type,
        "category": category or "Other",
        "description": description or category or "Finance transaction",
        "amount": round(_number(amount), 2),
        "module_id": module["id"],
        "module_name": module["name"],
        "unit_id": str(unit_id or ""),
        "unit_name": unit_name or "Organization-wide",
        "source": source or "",
        "destination": destination or "",
        "recipient": destination if transaction_type == "expense" else source,
        "method": method or "Unspecified",
        "status": status,
        "date": (transaction_date or date.today()).isoformat(),
        "origin": origin,
        "approvable": bool(approvable),
    }


def _transactions_for(organization):
    modules = _module_lookup(organization)
    currency = _organization_currency(organization, list(modules.values()))
    results = []

    for row in FinanceTransaction.query.filter_by(organization_id=organization.id).all():
        module = modules.get(str(row.module_id))
        if not module:
            continue
        entry = _transaction(
            transaction_id=f"finance-{row.id}",
            transaction_type=row.transaction_type,
            category=row.category,
            description=row.description,
            amount=row.amount,
            module=module,
            unit_id=row.unit_id,
            unit_name=row.unit_name,
            source=row.source,
            destination=row.destination,
            method=row.payment_method,
            status=row.status,
            transaction_date=row.transaction_date,
            origin="Finance entry",
            approvable=row.status.lower() == "pending",
        )
        entry["approval_id"] = row.id if row.status.lower() == "pending" else None
        results.append(entry)

    payments = EmployeePayment.query.filter_by(organization_id=organization.id).all()
    for payment in payments:
        employee = payment.employee
        profile = employee.profile if employee else None
        branch_id = (profile.branch_id if profile else None) or (employee.branch_id if employee else None)
        module_id = (profile.module_id if profile else None)
        branch = db.session.get(Branch, branch_id) if branch_id else None
        module_id = module_id or (branch.module_id if branch else None)
        if module_id is None and len(modules) == 1:
            module_id = next(iter(modules))
        module = modules.get(str(module_id))
        if not module:
            continue
        if branch and (
            branch.organization_id != organization.id
            or branch.module_id != module["id"]
        ):
            branch = None
        payment_status = (payment.status or "paid").lower()
        status = "Completed" if payment_status == "paid" else payment_status.replace("_", " ").title()
        results.append(_transaction(
            transaction_id=f"payroll-{payment.id}",
            transaction_type="expense",
            category=f"Employee payment · {(payment.payment_type or 'salary').replace('_', ' ').title()}",
            description=payment.note or f"{payment.period_label} payment",
            amount=payment.net_amount,
            module=module,
            unit_id=branch.id if branch else "",
            unit_name=branch.name if branch else "Organization-wide",
            source=organization.name,
            destination=employee.full_name if employee else "Employee",
            method=payment.payment_method,
            status=status,
            transaction_date=payment.paid_on,
            origin="Payroll",
        ))

    property_module_id = _module_id_for_domain(modules, "property")
    if property_module_id is not None:
        property_module = modules[str(property_module_id)]
        payments = (
            PropertyRentPayment.query
            .join(PropertyLease, PropertyRentPayment.lease_id == PropertyLease.id)
            .join(Property, PropertyLease.property_id == Property.id)
            .filter(Property.organization_id == organization.id)
            .all()
        )
        for payment in payments:
            if _number(payment.amount) <= 0 or not payment.lease or not payment.lease.property:
                continue
            lease = payment.lease
            property_row = lease.property
            unit = lease.unit
            unit_name = property_row.name
            if unit:
                unit_name += f" · Unit {unit.unit_number}"
            tenant = lease.tenant.legal_name if lease.tenant else "Tenant"
            results.append(_transaction(
                transaction_id=f"rent-{payment.id}",
                transaction_type="income",
                category=f"Rent receipt · {(payment.payment_type or 'rent').replace('_', ' ').title()}",
                description=f"{payment.period} payment" if payment.period else "Property payment received",
                amount=payment.amount,
                module=property_module,
                unit_id=property_row.id,
                unit_name=unit_name,
                source=tenant,
                destination=organization.name,
                method=payment.method,
                status="Completed",
                transaction_date=payment.payment_date,
                origin="Property Management",
            ))

        expenses = (
            PropertyExpense.query
            .join(Property, PropertyExpense.property_id == Property.id)
            .filter(Property.organization_id == organization.id)
            .all()
        )
        for expense in expenses:
            if _number(expense.amount) <= 0 or not expense.property:
                continue
            unit_name = expense.property.name
            if expense.unit:
                unit_name += f" · Unit {expense.unit.unit_number}"
            results.append(_transaction(
                transaction_id=f"property-expense-{expense.id}",
                transaction_type="expense",
                category=expense.category,
                description=expense.notes or f"{expense.category} expense",
                amount=expense.amount,
                module=property_module,
                unit_id=expense.property_id,
                unit_name=unit_name,
                source=organization.name,
                destination=expense.supplier or expense.property.name,
                method=expense.payment_method,
                status="Recorded",
                transaction_date=expense.expense_date,
                origin="Property Management expense",
            ))

    construction_module_id = _module_id_for_domain(modules, "construction")
    if construction_module_id is not None:
        construction_module = modules[str(construction_module_id)]
        sites = {
            row.id: row for row in ConstructionSite.query.filter_by(
                organization_id=organization.id
            ).all()
        }
        records = (
            ConstructionRecord.query
            .filter_by(organization_id=organization.id)
            .filter(ConstructionRecord.record_type.in_(("expenses", "purchase-orders")))
            .all()
        )
        for record in records:
            payload = record.payload or {}
            amount = _number(payload.get("amount", payload.get("total")))
            if amount <= 0:
                continue
            site = sites.get(record.site_id)
            is_order = record.record_type == "purchase-orders"
            results.append(_transaction(
                transaction_id=f"construction-record-{record.id}",
                transaction_type="expense",
                category="Purchase order commitment" if is_order else payload.get("category", "Construction expense"),
                description=record.title or payload.get("description") or record.record_type.replace("-", " ").title(),
                amount=amount,
                module=construction_module,
                unit_id=site.id if site else "",
                unit_name=site.name if site else "Construction site",
                source=organization.name,
                destination=payload.get("supplier") or payload.get("recipient") or (site.name if site else "Construction"),
                method=payload.get("payment_method"),
                status=("Cancelled" if record.status.lower() == "cancelled" else "Committed") if is_order else "Recorded",
                transaction_date=_parse_date(payload.get("date") or payload.get("expense_date"), record.created_at.date()),
                origin="Construction purchase order" if is_order else "Construction expense",
            ))

        procurement_orders = (
            ConstructionProcurementRecord.query
            .filter_by(organization_id=organization.id, record_type="order")
            .all()
        )
        for order in procurement_orders:
            payload = order.payload or {}
            amount = _number(payload.get("total"))
            if not amount:
                amount = sum(
                    _number(item.get("quantity")) * _number(item.get("unit_price"))
                    for item in payload.get("items") or []
                )
            if amount <= 0:
                continue
            site = sites.get(order.site_id)
            supplier = Supplier.query.filter_by(
                id=payload.get("supplier_id"),
                organization_id=organization.id,
            ).first() if payload.get("supplier_id") else None
            status = "Cancelled" if order.status.lower() == "cancelled" else "Committed"
            results.append(_transaction(
                transaction_id=f"construction-order-{order.id}",
                transaction_type="expense",
                category="Materials purchase commitment",
                description=f"Purchase order {order.reference}",
                amount=amount,
                module=construction_module,
                unit_id=site.id if site else "",
                unit_name=site.name if site else "Construction site",
                source=organization.name,
                destination=supplier.business_name if supplier else "Supplier",
                method=payload.get("payment_method"),
                status=status,
                transaction_date=order.created_at.date(),
                origin="Construction procurement order",
            ))

    results.sort(key=lambda item: (item["date"], item["id"]), reverse=True)
    return results


def _scoped_transactions():
    organization = g.finance_organization
    modules = _module_lookup(organization)
    results = _transactions_for(organization)
    module_id = request.args.get("module_id")
    unit_id = request.args.get("unit_id")
    transaction_type = request.args.get("type")
    status = request.args.get("status")
    origin = request.args.get("origin")

    if module_id:
        if str(module_id) not in modules:
            return None, ("The selected business domain is unavailable.", 404)
        results = [item for item in results if str(item["module_id"]) == str(module_id)]
    if unit_id:
        if not module_id:
            return None, ("Select a business domain before filtering by operating unit.", 400)
        results = [item for item in results if item["unit_id"] == str(unit_id)]
    if transaction_type:
        if transaction_type not in {"income", "expense"}:
            return None, ("Invalid transaction type filter.", 400)
        results = [item for item in results if item["type"] == transaction_type]
    if status:
        results = [item for item in results if item["status"].lower() == status.lower()]
    if origin:
        if origin != "payroll":
            return None, ("Invalid transaction origin filter.", 400)
        results = [item for item in results if item["origin"] == "Payroll"]
    return results, None


def _transaction_scope(row):
    module = _module_lookup(g.finance_organization).get(str(row["module_id"]))
    if module is None:
        return False
    return _finance_unit_allowed(
        g.finance_user, "finance.view", module, row.get("unit_id")
    )


def _finance_unit_allowed(user, permission_code, module, unit_id=None):
    if not unit_id:
        return has_workspace_permission(
            user, permission_code, module_id=module["id"]
        )
    resource_type = {
        "property": "property",
        "construction": "site",
        "retail": "branch",
    }.get(module["domain"], "branch")
    try:
        resource_id = int(unit_id)
    except (TypeError, ValueError):
        return False
    return has_workspace_permission(
        user,
        permission_code,
        module_id=module["id"],
        resource_type=resource_type,
        resource_id=resource_id,
    )


def _can_access_finance(permission_code):
    if (
        is_initial_workspace_owner(g.finance_user)
        and has_workspace_permission(g.finance_user, permission_code)
    ):
        return True
    return any(
        _finance_unit_allowed(g.finance_user, permission_code, module, unit["id"])
        for module in _finance_context(g.finance_organization)
        for unit in module["units"]
    ) or any(
        has_workspace_permission(
            g.finance_user, permission_code, module_id=module["id"]
        )
        for module in _finance_context(g.finance_organization)
    )


@finance_bp.before_request
def load_finance_identity():
    email = session.get("email")
    if not email:
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "error": "Sign in to access Finance."}), 401
        return redirect(url_for("home.home"))
    user = User.query.filter_by(email=email).first()
    if user is None or user.organization_id is None:
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "error": "A signed-in organization user is required."}), 403
        return redirect(url_for("home.home"))
    organization = Organization.query.filter_by(id=user.organization_id).first()
    if organization is None:
        if request.path.startswith("/api/"):
            return jsonify({"success": False, "error": "The user's organization could not be found."}), 403
        return redirect(url_for("home.home"))
    g.finance_user = user
    g.finance_organization = organization
    if request.endpoint in {
        "finance.finances_page",
        "finance.finance_modules",
        "finance.finance_summary",
        "finance.finance_transactions",
        "finance.payment_methods",
    } and not _can_access_finance("finance.view"):
        return jsonify({"success": False, "error": "You do not have permission to view Finance."}), 403
    if request.endpoint == "finance.create_transaction":
        data = request.get_json(silent=True) or {}
        module = _module_lookup(organization).get(str(data.get("module_id") or ""))
        if not module or not (
            has_workspace_permission(user, "finance.create", module_id=module["id"])
            or any(
                _finance_unit_allowed(user, "finance.create", module, unit["id"])
                for unit in module["units"]
            )
        ):
            return jsonify({"success": False, "error": "You do not have permission to create this financial record."}), 403
    if request.endpoint == "finance.approve_transaction":
        transaction_id = request.view_args.get("transaction_id") if request.view_args else None
        row = FinanceTransaction.query.filter_by(
            id=transaction_id, organization_id=organization.id
        ).first()
        module = _module_lookup(organization).get(str(row.module_id)) if row else None
        if not row or not module or not _finance_unit_allowed(
            user, "finance.approve", module, row.unit_id
        ):
            return jsonify({"success": False, "error": "You do not have permission to approve this financial record."}), 403


def _render_finance_page():
    return render_template("dashboard/partials/finance.html")


@finance_bp.route("/dashboard/finances")
def finances_page():
    return _render_finance_page()


@finance_bp.route("/api/finance/modules")
def finance_modules():
    organization = g.finance_organization
    modules = []
    for module in _finance_context(organization):
        module_wide = has_workspace_permission(
            g.finance_user, "finance.view", module_id=module["id"]
        )
        units = module["units"] if module_wide else [
            unit for unit in module["units"]
            if _finance_unit_allowed(
                g.finance_user, "finance.view", module, unit["id"]
            )
        ]
        if module_wide or units:
            modules.append({**module, "units": units})
    return jsonify({
        "modules": modules,
        "management_scope": (
            ManagementScope.SINGLE_DOMAIN.value
            if not is_initial_workspace_owner(g.finance_user)
            else (
                _enum_value(organization.management_scope).value
                if hasattr(_enum_value(organization.management_scope), "value")
                else _enum_value(organization.management_scope)
            )
        ),
        "currency": _organization_currency(organization, modules),
    })


@finance_bp.route("/api/finance/summary")
def finance_summary():
    results, error = _scoped_transactions()
    if error:
        return jsonify({"success": False, "error": error[0]}), error[1]
    results = [item for item in results if _transaction_scope(item)]
    completed = [item for item in results if item["status"].lower() in _COMPLETED_STATUSES]
    pending = [item for item in results if item["status"].lower() in _PENDING_STATUSES]
    income = sum(item["amount"] for item in completed if item["type"] == "income")
    expenses = sum(item["amount"] for item in completed if item["type"] == "expense")
    pending_amount = sum(item["amount"] for item in pending)
    return jsonify({
        "currency": _organization_currency(g.finance_organization, _org_modules(g.finance_organization)),
        "income": round(income, 2),
        "expenses": round(expenses, 2),
        "balance": round(income - expenses, 2),
        "pending_amount": round(pending_amount, 2),
        "pending_count": len(pending),
        "transaction_count": len(results),
    })


@finance_bp.route("/api/finance/transactions", methods=["GET"])
def finance_transactions():
    results, error = _scoped_transactions()
    if error:
        return jsonify({"success": False, "error": error[0]}), error[1]
    return jsonify({"transactions": [item for item in results if _transaction_scope(item)]})


@finance_bp.route("/api/finance/transactions", methods=["POST"])
def create_transaction():
    organization = g.finance_organization
    data = request.get_json(silent=True) or {}
    missing = [
        key for key in ("type", "category", "description", "amount", "module_id")
        if data.get(key) in (None, "")
    ]
    if missing:
        return jsonify({"success": False, "error": "Complete the required transaction fields.", "fields": missing}), 400
    transaction_type = str(data["type"]).lower()
    if transaction_type not in {"income", "expense"}:
        return jsonify({"success": False, "error": "Transaction type must be income or expense."}), 422
    try:
        amount = float(data["amount"])
    except (TypeError, ValueError):
        amount = 0
    if not math.isfinite(amount) or amount <= 0:
        return jsonify({"success": False, "error": "Enter an amount greater than zero."}), 422

    module = _module_lookup(organization).get(str(data["module_id"]))
    if not module:
        return jsonify({"success": False, "error": "The selected business domain is unavailable."}), 422
    unit_id = str(data.get("unit_id") or "")
    unit_name = "Organization-wide"
    if module["units"]:
        unit = next((item for item in module["units"] if item["id"] == unit_id), None)
        if not unit:
            return jsonify({"success": False, "error": "Select an operating unit in the chosen business domain."}), 422
        unit_name = unit["name"]
    elif unit_id:
        return jsonify({"success": False, "error": "This business domain has no matching operating unit."}), 422
    if unit_id and not any(item["id"] == unit_id for item in module["units"]):
        return jsonify({"success": False, "error": "The selected operating unit is invalid."}), 422
    if not _finance_unit_allowed(g.finance_user, "finance.create", module, unit_id):
        return jsonify({"success": False, "error": "You do not have permission to create a record in this operating unit."}), 403

    category = str(data.get("category") or "").strip()
    description = str(data.get("description") or "").strip()
    if not category or not description:
        return jsonify({"success": False, "error": "Enter a category and description."}), 422
    recipient = str(data.get("recipient") or "").strip()
    source = str(data.get("source") or "").strip()
    destination = str(data.get("destination") or "").strip()
    if transaction_type == "income":
        source = source or recipient or "Unspecified payer"
        destination = destination or organization.name
    else:
        source = source or organization.name
        destination = destination or recipient or "Unspecified recipient"
    transaction_date = _parse_date(data.get("date"))
    if data.get("date") and transaction_date is None:
        return jsonify({"success": False, "error": "Enter a valid transaction date."}), 422

    row = FinanceTransaction(
        organization_id=organization.id,
        module_id=module["id"],
        unit_id=unit_id,
        unit_name=unit_name,
        transaction_type=transaction_type,
        category=category[:80],
        description=description[:500],
        amount=round(amount, 2),
        currency=_organization_currency(organization, [module]),
        source=source[:180],
        destination=destination[:180],
        payment_method=str(data.get("method") or "Unspecified")[:40],
        status="Pending",
        transaction_date=transaction_date or date.today(),
        created_by_id=g.finance_user.id,
    )
    db.session.add(row)
    db.session.commit()
    return jsonify({"success": True, "transaction": next(
        item for item in _transactions_for(organization) if item["id"] == f"finance-{row.id}"
    )}), 201


@finance_bp.route("/api/finance/transactions/<int:transaction_id>/approve", methods=["POST"])
def approve_transaction(transaction_id):
    row = FinanceTransaction.query.filter_by(
        id=transaction_id,
        organization_id=g.finance_organization.id,
    ).first()
    if row is None:
        return jsonify({"success": False, "error": "Transaction not found."}), 404
    module = _module_lookup(g.finance_organization).get(str(row.module_id))
    if not module or not _finance_unit_allowed(
        g.finance_user, "finance.approve", module, row.unit_id
    ):
        return jsonify({"success": False, "error": "You do not have permission to approve this transaction."}), 403
    if row.status.lower() != "pending":
        return jsonify({"success": False, "error": "Only pending Finance entries can be approved."}), 409
    row.status = "Completed"
    db.session.commit()
    transaction = next(
        item for item in _transactions_for(g.finance_organization)
        if item["id"] == f"finance-{row.id}"
    )
    return jsonify({"success": True, "transaction": transaction})


@finance_bp.route("/api/finance/payment-methods")
def payment_methods():
    return jsonify({"methods": ["M-PESA", "Bank", "Cash", "Card", "Other"]})
