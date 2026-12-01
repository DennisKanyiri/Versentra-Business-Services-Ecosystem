import csv
from datetime import date, datetime, timedelta
from io import BytesIO, StringIO
import json
import re

from flask import (
    Blueprint,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    session,
    url_for,
)

from app.models import db
from app.models.core.branches import Branch
from app.models.core.employee_payment import EmployeePayment
from app.models.core.modules import Module
from app.models.core.organization_modules import OrganizationModule
from app.models.core.organizations import ManagementScope, Organization
from app.models.core.saved_report import SavedReport
from app.models.core.roles import RoleStatus
from app.models.core.users import AccountStatus, User
from app.models.core.employees import Employee
from app.models.modules.construction.procurement import ConstructionProcurementRecord
from app.models.modules.construction.projects import ConstructionRecord, ConstructionSite
from app.models.modules.property.leases import PropertyLease
from app.models.modules.property.maintenance import PropertyMaintenance
from app.models.modules.property.properties import Property
from app.models.modules.property.tenants import Tenant
from app.models.modules.property.units import PropertyUnit
from app.models.modules.retail.customers import RetailCustomer
from app.security.workspace_permissions import (
    account_accessible_module_ids,
    has_workspace_permission,
    is_initial_workspace_owner,
    single_account_module_id,
)
from .finance import _transactions_for


reports_bp = Blueprint("reports", __name__)

_REPORT_TYPES = {
    "financial": ("Financial report", "Recorded income, expenses and payments.", "fa-wallet"),
    "operations": ("Operations report", "Domain-specific operating records.", "fa-gears"),
    "employees": ("Employee report", "Employee details and recorded payroll.", "fa-users"),
    "customers": ("Customer report", "Customer records for the selected business domain.", "fa-user-group"),
    "module": ("Module report", "An overview of one enabled business domain.", "fa-layer-group"),
    "unit": ("Operating unit report", "A focused report for one property, site or branch.", "fa-building"),
}
_FORMAT_TYPES = {"CSV", "JSON"}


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


def _active_modules(organization, user=None):
    linked = (
        OrganizationModule.query
        .filter_by(organization_id=organization.id)
        .order_by(OrganizationModule.id)
        .all()
    )
    modules = []
    seen = set()
    for subscription in linked:
        status = getattr(subscription.status, "value", subscription.status)
        if str(status).lower() not in {"active", "trial"}:
            continue
        module = subscription.module or Module.query.get(subscription.module_id)
        if module is None or module.id in seen:
            continue
        seen.add(module.id)
        modules.append({
            "id": module.id,
            "name": module.name,
            "domain": _domain_for_name(module.name),
            "settings": subscription.settings or {},
        })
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
    if organization.management_scope == ManagementScope.SINGLE_DOMAIN:
        return modules[:1]
    return modules


def _unit_list(organization_id, module):
    if module["domain"] == "property":
        properties = Property.query.filter_by(organization_id=organization_id).order_by(Property.name).all()
        return [{"id": str(row.id), "name": row.name} for row in properties]
    if module["domain"] == "construction":
        sites = ConstructionSite.query.filter_by(organization_id=organization_id).order_by(ConstructionSite.name).all()
        return [{"id": str(row.id), "name": row.name} for row in sites]
    branches = Branch.query.filter_by(
        organization_id=organization_id,
        module_id=module["id"],
    ).order_by(Branch.name).all()
    return [{"id": str(row.id), "name": row.name} for row in branches]


def _report_cards(modules, single_domain):
    cards = []
    organization_scope = (
        f"module-{modules[0]['id']}"
        if single_domain and modules else "organization"
    )
    cards.append({
        "type": "financial",
        "scope": organization_scope,
        "name": "Financial activity",
        "description": "Review recorded income, expenses and payments. Amounts remain identified by business domain and currency.",
        "icon": "fa-wallet",
        "context": "All enabled domains" if len(modules) > 1 else (modules[0]["name"] if modules else "Organization"),
    })
    cards.append({
        "type": "employees",
        "scope": organization_scope,
        "name": "Employees & payroll",
        "description": "See your organization’s employee register and recorded payroll payments.",
        "icon": "fa-users",
        "context": "People",
    })

    for module in modules:
        module_scope = f"module-{module['id']}"
        domain = module["domain"]
        if domain == "property":
            cards.extend([
                {
                    "type": "operations",
                    "scope": module_scope,
                    "name": "Property portfolio",
                    "description": "Review properties, unit counts, occupancy, active leases and maintenance activity.",
                    "icon": "fa-city",
                    "context": module["name"],
                },
                {
                    "type": "customers",
                    "scope": module_scope,
                    "name": "Tenant directory",
                    "description": "Prepare a directory of tenants registered in Property Management.",
                    "icon": "fa-key",
                    "context": module["name"],
                },
            ])
        elif domain == "construction":
            cards.extend([
                {
                    "type": "operations",
                    "scope": module_scope,
                    "name": "Project & site activity",
                    "description": "Review site status, project progress, budgets, records and purchase orders.",
                    "icon": "fa-helmet-safety",
                    "context": module["name"],
                },
                {
                    "type": "financial",
                    "scope": module_scope,
                    "name": "Project financial activity",
                    "description": "Review recorded project costs and purchase-order commitments.",
                    "icon": "fa-coins",
                    "context": module["name"],
                },
            ])
        elif domain == "retail":
            cards.extend([
                {
                    "type": "customers",
                    "scope": module_scope,
                    "name": "Retail customer directory",
                    "description": "Prepare a directory of customers registered in Retail & Commerce.",
                    "icon": "fa-user-group",
                    "context": module["name"],
                },
                {
                    "type": "module",
                    "scope": module_scope,
                    "name": "Store & branch register",
                    "description": "Review the operating units registered for this retail domain.",
                    "icon": "fa-shop",
                    "context": module["name"],
                },
            ])
        else:
            cards.append({
                "type": "module",
                "scope": module_scope,
                "name": f"{module['name']} overview",
                "description": f"Review the operating units registered for {module['name']}.",
                "icon": "fa-layer-group",
                "context": module["name"],
            })

        if module.get("units"):
            cards.append({
                "type": "unit",
                "scope": f"unit-{module['id']}-{module['units'][0]['id']}",
                "name": f"{module['unit_label']} report",
                "description": f"Choose a specific {module['unit_label'].lower()} in the report setup.",
                "icon": "fa-building",
                "context": module["name"],
            })
    return cards


def _report_type_options(modules):
    domains = {module["domain"] for module in modules}
    labels = {
        "operations": "Operations report",
        "customers": "Customer report",
        "module": "Business area report",
        "unit": "Operating unit report",
    }
    if domains == {"property"}:
        labels.update({
            "operations": "Property activity report",
            "customers": "Tenant report",
            "unit": "Property report",
        })
    elif domains == {"construction"}:
        labels.update({
            "operations": "Project & site activity report",
            "unit": "Project site report",
        })
    elif domains == {"retail"}:
        labels.update({
            "customers": "Retail customer report",
            "module": "Store & branch report",
            "unit": "Store report",
        })
    elif {"property", "retail"}.issubset(domains):
        labels["customers"] = "Customer & tenant report"

    return [
        {
            "id": key,
            "name": labels.get(key, value[0]),
            "description": value[1],
            "icon": value[2],
        }
        for key, value in _REPORT_TYPES.items()
    ]


def _report_context():
    email = session.get("email")
    if not email:
        return None, (jsonify({"status": "error", "message": "Sign in to access Reports."}), 401)
    user = User.query.filter_by(email=email).first()
    if (
        user is None
        or user.organization_id is None
        or user.account_status != AccountStatus.ACTIVE
    ):
        return None, (jsonify({"status": "error", "message": "A signed-in organization user is required."}), 403)
    organization = db.session.get(Organization, user.organization_id)
    if organization is None:
        return None, (jsonify({"status": "error", "message": "The user's organization could not be found."}), 403)
    return (user, organization), None


def _has_report_permission(user, permission_code):
    modules = _active_modules(user.organization, user)
    if is_initial_workspace_owner(user):
        return has_workspace_permission(user, permission_code)
    return any(
        _report_scope_allowed(user, permission_code, module)
        or any(
            _report_scope_allowed(user, permission_code, module, unit["id"])
            for unit in _unit_list(user.organization_id, module)
        )
        for module in modules
    )


def _report_scope_allowed(user, permission_code, module, unit_id=None):
    if module is None:
        return has_workspace_permission(user, permission_code)
    if unit_id in (None, ""):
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


def _report_is_visible(user, report):
    modules = {
        module["id"]: module
        for module in _active_modules(user.organization, user)
    }
    if not is_initial_workspace_owner(user) and report.module_id is None:
        return False
    if report.module_id is not None and report.module_id not in modules:
        return False
    return _report_scope_allowed(
        user,
        "reports.view",
        modules.get(report.module_id),
        report.unit_id,
    )


def _can_report_action(user, permission_code, modules):
    return (
        is_initial_workspace_owner(user)
        and has_workspace_permission(user, permission_code)
    ) or any(
        _report_scope_allowed(user, permission_code, module)
        or any(
            _report_scope_allowed(user, permission_code, module, unit["id"])
            for unit in _unit_list(user.organization_id, module)
        )
        for module in modules
    )


def _require_permission(permission_code):
    context, error = _report_context()
    if error:
        return None, error
    user, organization = context
    modules = _active_modules(organization, user)
    if not _can_report_action(user, permission_code, modules):
        return None, (jsonify({"status": "error", "message": "You do not have permission to access this report action."}), 403)
    return context, None


def _parse_scope(organization, modules, value, single_domain=False):
    if value == "organization":
        if single_domain:
            return None, ("Single-domain reports must be scoped to the enabled module.", 422)
        return {"module": None, "unit_id": "", "label": "Entire organization"}, None

    match = re.fullmatch(r"module-(\d+)", str(value or ""))
    if match:
        module = next((item for item in modules if item["id"] == int(match.group(1))), None)
        if module is None:
            return None, ("The selected business domain is unavailable.", 422)
        return {"module": module, "unit_id": "", "label": module["name"]}, None

    match = re.fullmatch(r"unit-(\d+)-(\d+)", str(value or ""))
    if match:
        module = next((item for item in modules if item["id"] == int(match.group(1))), None)
        if module is None:
            return None, ("The selected business domain is unavailable.", 422)
        unit_id = match.group(2)
        unit = next((item for item in _unit_list(organization.id, module) if item["id"] == unit_id), None)
        if unit is None:
            return None, ("The selected operating unit is unavailable.", 422)
        return {
            "module": module,
            "unit_id": unit_id,
            "label": f"{module['name']} · {unit['name']}",
            "unit_name": unit["name"],
        }, None

    return None, ("Choose a valid report scope.", 422)


def _period_window(value):
    today = date.today()
    if value == "current":
        start = today.replace(day=1)
        return "Month to date", start, today + timedelta(days=1)
    days = {"7d": 7, "30d": 30, "90d": 90, "12m": 365}.get(value)
    if days is None:
        return None, None, None
    label = "Last 12 months" if value == "12m" else f"Last {days} days"
    return label, today - timedelta(days=days - 1), today + timedelta(days=1)


def _currency_by_module(organization, modules):
    settings = {module["id"]: module.get("settings") or {} for module in modules}
    result = {}
    for module in modules:
        currency = settings[module["id"]].get("currency")
        result[module["id"]] = currency.upper() if isinstance(currency, str) and re.fullmatch(r"[A-Za-z]{3}", currency) else "Unspecified"
    return result


def _financial_rows(organization, modules, scope, start, end, currencies):
    module_ids = {module["id"] for module in modules}
    selected_module = scope["module"]
    selected_id = selected_module["id"] if selected_module else None
    unit_id = scope["unit_id"]
    rows = []
    for item in _transactions_for(organization):
        item_module_id = int(item["module_id"])
        if item_module_id not in module_ids or (selected_id is not None and item_module_id != selected_id):
            continue
        transaction_date = date.fromisoformat(item["date"])
        if not start <= transaction_date < end:
            continue
        if unit_id and item["unit_id"] != unit_id:
            continue
        module = next(module for module in modules if module["id"] == item_module_id)
        rows.append({
            "module": module["name"],
            "currency": currencies[item_module_id],
            "date": item["date"],
            "type": item["type"],
            "category": item["category"],
            "description": item["description"],
            "amount": item["amount"],
            "status": item["status"],
            "source": item["source"],
            "destination": item["destination"],
            "operating_unit": item["unit_name"],
            "origin": item["origin"],
        })
    return rows


def _operation_rows(organization, modules, scope, start, end):
    selected = scope["module"]
    selected_id = selected["id"] if selected else None
    unit_id = scope["unit_id"]
    rows = []
    for module in modules:
        if selected_id is not None and module["id"] != selected_id:
            continue
        domain = module["domain"]
        if domain == "property":
            query = Property.query.filter_by(organization_id=organization.id)
            if unit_id:
                query = query.filter(Property.id == int(unit_id))
            for prop in query.order_by(Property.name).all():
                units = PropertyUnit.query.filter_by(property_id=prop.id).all()
                leases = PropertyLease.query.filter(
                    PropertyLease.property_id == prop.id,
                    PropertyLease.status.in_(("active", "expiring_soon")),
                ).all()
                maintenance = PropertyMaintenance.query.filter(
                    PropertyMaintenance.property_id == prop.id,
                    PropertyMaintenance.reported_date >= start,
                    PropertyMaintenance.reported_date < end,
                ).all()
                rows.append({
                    "module": module["name"], "record_type": "Property",
                    "name": prop.name, "status": prop.status,
                    "units": len(units),
                    "occupied_units": sum(1 for unit in units if (unit.status or "").lower() == "occupied"),
                    "active_leases": len(leases), "maintenance_reported": len(maintenance),
                })
        elif domain == "construction":
            query = ConstructionSite.query.filter_by(organization_id=organization.id)
            if unit_id:
                query = query.filter(ConstructionSite.id == int(unit_id))
            for site in query.order_by(ConstructionSite.name).all():
                records = ConstructionRecord.query.filter(
                    ConstructionRecord.organization_id == organization.id,
                    ConstructionRecord.site_id == site.id,
                    ConstructionRecord.created_at >= datetime.combine(start, datetime.min.time()),
                    ConstructionRecord.created_at < datetime.combine(end, datetime.min.time()),
                ).all()
                orders = ConstructionProcurementRecord.query.filter(
                    ConstructionProcurementRecord.organization_id == organization.id,
                    ConstructionProcurementRecord.site_id == site.id,
                    ConstructionProcurementRecord.record_type == "order",
                    ConstructionProcurementRecord.created_at >= datetime.combine(start, datetime.min.time()),
                    ConstructionProcurementRecord.created_at < datetime.combine(end, datetime.min.time()),
                ).all()
                rows.append({
                    "module": module["name"], "record_type": "Construction site",
                    "name": site.name, "status": site.status,
                    "progress_percent": site.progress, "budget": site.budget,
                    "records_in_period": len(records), "purchase_orders_in_period": len(orders),
                })
        else:
            query = Branch.query.filter_by(
                organization_id=organization.id,
                module_id=module["id"],
            )
            if unit_id:
                query = query.filter(Branch.id == int(unit_id))
            for branch in query.order_by(Branch.name).all():
                rows.append({
                    "module": module["name"], "record_type": "Operating unit",
                    "name": branch.name, "status": "Active" if branch.is_active else "Inactive",
                })
    return rows


def _employee_rows(organization, modules, scope, start, end):
    module = scope["module"]
    selected_module_id = module["id"] if module else None
    unit_id = scope["unit_id"]
    rows = []
    employees = Employee.query.filter_by(organization_id=organization.id).order_by(Employee.full_name).all()
    module_names = {item["id"]: item["name"] for item in modules}
    selected_domain = module["domain"] if module else None
    for employee in employees:
        profile = employee.profile
        branch = profile.branch if profile and profile.branch else employee.branch
        employee_module_id = (profile.module_id if profile else None) or (branch.module_id if branch else None)
        if employee_module_id is None and len(modules) == 1:
            employee_module_id = modules[0]["id"]
        if employee_module_id not in module_names:
            continue
        if selected_module_id is not None and employee_module_id != selected_module_id:
            continue
        if unit_id:
            if selected_domain == "property":
                property_row = branch.property if branch else None
                if property_row is None or str(property_row.id) != unit_id:
                    continue
            elif selected_domain == "construction":
                continue
            elif branch is None or str(branch.id) != unit_id:
                continue
        rows.append({
            "module": module_names[employee_module_id],
            "record_type": "Employee",
            "name": employee.full_name,
            "status": employee.employment_status or "Unspecified",
            "email": employee.email or "",
            "operating_unit": branch.name if branch else "Organization-wide",
        })
        payments = EmployeePayment.query.filter(
            EmployeePayment.organization_id == organization.id,
            EmployeePayment.employee_id == employee.id,
            EmployeePayment.paid_on >= start,
            EmployeePayment.paid_on < end,
        ).order_by(EmployeePayment.paid_on).all()
        for payment in payments:
            rows.append({
                "module": module_names[employee_module_id],
                "record_type": "Payroll payment",
                "name": employee.full_name,
                "date": payment.paid_on.isoformat(),
                "period": payment.period_label,
                "amount": payment.net_amount,
                "status": payment.status,
                "operating_unit": branch.name if branch else "Organization-wide",
            })
    return rows


def _customer_rows(organization, modules, scope):
    selected = scope["module"]
    selected_id = selected["id"] if selected else None
    unit_id = scope["unit_id"]
    rows = []
    domains = {module["domain"]: module["name"] for module in modules}
    if "property" in domains and (selected_id is None or selected["domain"] == "property"):
        query = Tenant.query.filter_by(organization_id=organization.id)
        for tenant in query.order_by(Tenant.legal_name).all():
            if unit_id:
                has_lease_in_unit = PropertyLease.query.filter_by(
                    tenant_id=tenant.id,
                    property_id=int(unit_id),
                ).first()
                if not has_lease_in_unit:
                    continue
            rows.append({
                "module": domains["property"], "record_type": "Tenant",
                "name": tenant.legal_name, "status": tenant.status,
                "email": tenant.email or "", "phone": tenant.phone or "",
            })
    if "retail" in domains and (selected_id is None or selected["domain"] == "retail"):
        if unit_id:
            return rows
        for customer in RetailCustomer.query.filter_by(
            organization_id=organization.id,
        ).order_by(RetailCustomer.name).all():
            rows.append({
                "module": domains["retail"], "record_type": "Retail customer",
                "name": customer.name, "status": customer.status,
                "email": customer.email or "", "phone": customer.phone or "",
            })
    return rows


def _build_snapshot(organization, modules, scope, report_type, start, end, currencies):
    if report_type == "financial":
        rows = _financial_rows(organization, modules, scope, start, end, currencies)
    elif report_type == "employees":
        rows = _employee_rows(organization, modules, scope, start, end)
    elif report_type == "customers":
        rows = _customer_rows(organization, modules, scope)
    else:
        rows = _operation_rows(organization, modules, scope, start, end)

    summary = {"record_count": len(rows)}
    if report_type == "financial":
        grouped = {}
        for item in rows:
            key = (item["module"], item["currency"], item["type"], item["status"])
            grouped[key] = grouped.get(key, 0.0) + float(item["amount"])
        summary["financial_totals"] = [
            {
                "module": module_name,
                "currency": currency,
                "type": transaction_type,
                "status": status,
                "amount": round(amount, 2),
            }
            for (module_name, currency, transaction_type, status), amount in sorted(grouped.items())
        ]

    return {
        "organization": organization.name,
        "report_type": report_type,
        "scope": scope["label"],
        "period_start": start.isoformat(),
        "period_end_exclusive": end.isoformat(),
        "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
        "note": (
            "Financial amounts include their module and currency; unlike currencies are not combined."
            if report_type == "financial" else ""
        ),
        "summary": summary,
        "rows": rows,
    }


def _serialize_report(report):
    report_type = report.report_type
    return {
        "id": report.id,
        "name": report.title,
        "category": _REPORT_TYPES[report_type][0],
        "scope": report.scope_label,
        "period": report.period_label,
        "created": report.created_at.strftime("%b %d, %Y").replace(" 0", " "),
        "format": report.export_format,
        "status": "Ready",
        "download_url": url_for("reports.download_report", report_id=report.id),
    }


@reports_bp.route("/dashboard/reports")
def reports():
    context, error = _require_permission("reports.view")
    if error:
        if error[1] == 401:
            return redirect(url_for("home.home"))
        return error
    user, organization = context
    modules = []
    for module in _active_modules(organization, user):
        module_units = _unit_list(organization.id, module)
        allowed_units = [
            unit for unit in module_units
            if _report_scope_allowed(
                user, "reports.view", module, unit["id"]
            )
        ]
        if _report_scope_allowed(user, "reports.view", module) or allowed_units:
            modules.append({
                **module,
                "units": module_units if _report_scope_allowed(
                    user, "reports.view", module
                ) else allowed_units,
            })
    single_domain = (
        organization.management_scope == ManagementScope.SINGLE_DOMAIN
        or not is_initial_workspace_owner(user)
    )
    module_cards = []
    unit_labels = {
        "property": "Property",
        "construction": "Project site",
        "retail": "Store",
    }
    for module in modules:
        module_cards.append({
            **module,
            "unit_label": unit_labels.get(module["domain"], "Operating unit"),
            "units": _unit_list(organization.id, module),
            "report_count": SavedReport.query.filter_by(
                organization_id=organization.id,
                module_id=module["id"],
            ).count(),
        })
    report_cards = _report_cards(module_cards, single_domain)
    recent_reports = [
        report for report in SavedReport.query.filter_by(
            organization_id=organization.id
        ).order_by(SavedReport.created_at.desc(), SavedReport.id.desc()).limit(200)
        if _report_is_visible(user, report)
    ][:50]
    return render_template(
        "dashboard/partials/reports.html",
        organization=organization,
        modules=module_cards,
        recent_reports=[_serialize_report(item) for item in recent_reports],
        report_types=_report_type_options(module_cards),
        report_cards=report_cards,
        single_domain=single_domain,
        can_create=_can_report_action(user, "reports.create", modules),
        can_export=_can_report_action(user, "reports.export", modules),
    )


@reports_bp.route("/dashboard/reports/data")
def reports_data():
    context, error = _require_permission("reports.view")
    if error:
        return error
    _, organization = context
    reports = [
        report for report in SavedReport.query.filter_by(
            organization_id=organization.id
        ).order_by(SavedReport.created_at.desc(), SavedReport.id.desc()).limit(200)
        if _report_is_visible(context[0], report)
    ][:50]
    return jsonify({
        "status": "success",
        "can_export": _has_report_permission(context[0], "reports.export"),
        "reports": [_serialize_report(item) for item in reports],
    })


@reports_bp.route("/dashboard/reports/generate", methods=["POST"])
def generate_report():
    context, error = _require_permission("reports.create")
    if error:
        return error
    user, organization = context
    data = request.get_json(silent=True) or {}
    report_type = str(data.get("report_type") or "")
    if report_type not in _REPORT_TYPES:
        return jsonify({"status": "error", "message": "Choose a supported report type."}), 422
    export_format = str(data.get("format") or "CSV").upper()
    if export_format not in _FORMAT_TYPES:
        return jsonify({"status": "error", "message": "Choose CSV or JSON as the report format."}), 422

    single_domain = (
        organization.management_scope == ManagementScope.SINGLE_DOMAIN
        or not is_initial_workspace_owner(user)
    )
    modules = _active_modules(organization, user)
    scope, scope_error = _parse_scope(
        organization,
        modules,
        data.get("scope"),
        single_domain=single_domain,
    )
    if scope_error:
        return jsonify({"status": "error", "message": scope_error[0]}), scope_error[1]
    if report_type == "unit" and not scope.get("unit_id"):
        return jsonify({"status": "error", "message": "Choose a specific operating unit for a Unit Report."}), 422
    if not _report_scope_allowed(
        user, "reports.create", scope["module"], scope.get("unit_id")
    ):
        return jsonify({"status": "error", "message": "You do not have permission to create a report for this scope."}), 403

    period_label, start, end = _period_window(data.get("period") or "current")
    if start is None:
        return jsonify({"status": "error", "message": "Choose a supported reporting period."}), 422
    currencies = _currency_by_module(organization, modules)
    snapshot = _build_snapshot(
        organization, modules, scope, report_type, start, end, currencies,
    )
    row = SavedReport(
        organization_id=organization.id,
        module_id=scope["module"]["id"] if scope["module"] else None,
        unit_id=scope["unit_id"],
        report_type=report_type,
        title=_REPORT_TYPES[report_type][0],
        scope_label=scope["label"],
        period_label=period_label,
        period_start=start,
        period_end=end - timedelta(days=1),
        export_format=export_format,
        snapshot=snapshot,
        created_by_id=user.id,
    )
    db.session.add(row)
    db.session.commit()
    return jsonify({
        "status": "success",
        "message": "Report generated and saved.",
        "report": _serialize_report(row),
        "can_export": _has_report_permission(user, "reports.export"),
    }), 201


@reports_bp.route("/dashboard/reports/<int:report_id>/download")
def download_report(report_id):
    context, error = _require_permission("reports.export")
    if error:
        return error
    user, organization = context
    report = SavedReport.query.filter_by(
        id=report_id,
        organization_id=organization.id,
    ).first_or_404()
    if not _report_is_visible(context[0], report) or not _report_scope_allowed(
        context[0], "reports.export",
        next((module for module in _active_modules(organization, user) if module["id"] == report.module_id), None),
        report.unit_id,
    ):
        return jsonify({"status": "error", "message": "You do not have permission to export this report."}), 403
    filename = f"report-{report.id}-{report.report_type}.{report.export_format.lower()}"
    if report.export_format == "JSON":
        content = json.dumps(report.snapshot, ensure_ascii=False, indent=2).encode("utf-8")
        return send_file(
            BytesIO(content),
            mimetype="application/json",
            as_attachment=True,
            download_name=filename,
        )

    output = StringIO(newline="")
    rows = report.snapshot.get("rows") or []
    metadata = {
        "organization": report.snapshot.get("organization", ""),
        "report_type": report.snapshot.get("report_type", ""),
        "scope": report.snapshot.get("scope", ""),
        "period_start": report.snapshot.get("period_start", ""),
        "period_end_exclusive": report.snapshot.get("period_end_exclusive", ""),
        "generated_at": report.snapshot.get("generated_at", ""),
    }
    keys = list(dict.fromkeys([
        *metadata,
        *(key for item in rows for key in item),
    ]))
    if not rows:
        keys.append("message")
    writer = csv.DictWriter(output, fieldnames=keys, extrasaction="ignore")
    writer.writeheader()
    if rows:
        writer.writerows({**metadata, **item} for item in rows)
    else:
        writer.writerow({**metadata, "message": "No matching records for this report period."})
    buffer = BytesIO(output.getvalue().encode("utf-8-sig"))
    return send_file(
        buffer,
        mimetype="text/csv",
        as_attachment=True,
        download_name=filename,
    )
