from calendar import monthrange
from datetime import date, timedelta
from functools import wraps
import math

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy import and_, or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from .. import db
from ..models.core.branches import Branch
from ..models.core.employee_attendance import EmployeeAttendance
from ..models.core.employee_payment import EmployeePayment, EmployeePaymentGroup
from ..models.core.employee_payroll_settings import EmployeePayrollSettings
from ..models.core.employee_profile import EmployeeProfile
from ..models.core.employees import Employee
from ..models.core.modules import Module
from ..models.core.organization_modules import OrganizationModule, ModuleSubscriptionStatus
from ..models.core.roles import Role, RoleStatus
from ..models.core.users import User
from ..models.modules.construction.projects import ConstructionSite, ConstructionRecord
from ..security.workspace_permissions import has_workspace_permission

employees_bp = Blueprint("employees", __name__, url_prefix="/employees")

ORGANIZATION_ROLES = ["Executive", "Operations Manager", "Supervisor", "Coordinator", "Staff"]
EMPLOYMENT_TYPES = ["Permanent", "Contract", "Temporary", "Casual", "Consultant", "Volunteer"]
PAYMENT_BASES = ["Salary", "Daily rate", "Hourly rate", "Contract amount", "Commission"]
PAYMENT_FREQUENCIES = ["Hourly", "Daily", "Weekly", "Bi-weekly", "Monthly", "Quarterly", "Project completion"]
PAYMENT_METHODS = ["Cash", "M-PESA", "Bank transfer", "Cheque", "Other"]
DEDUCTION_TYPES = ["Advance", "Loan", "Other"]
ATTENDANCE_STATUSES = {"present", "absent", "leave", "late", "unmarked"}
ABSENT_DEDUCTION_FREQUENCIES = ("daily", "weekly", "hourly", "monthly")
STANDARD_PAYMENT_FREQUENCIES = ("hourly", "daily", "weekly", "bi-weekly", "monthly", "quarterly")


@employees_bp.errorhandler(404)
def employees_not_found(error):
    if request.path.startswith("/api/"):
        return _json_error("The requested employee record was not found.", 404)
    return "Not found", 404


def _json_error(message, status=400):
    return jsonify({"status": "error", "message": message}), status


@employees_bp.before_request
def load_signed_in_organization():
    email = session.get("email")
    if not email:
        if request.path.startswith("/api/"):
            return _json_error("Authentication is required.", 401)
        return redirect(url_for("home.home"))

    user = User.query.filter_by(email=email).first()
    if not user or not user.organization_id:
        if request.path.startswith("/api/"):
            return _json_error("An organization is required.", 403)
        return redirect(url_for("home.home"))
    g.employee_user = user
    g.employee_organization_id = user.organization_id
    permission_code = _employee_request_permission()
    if permission_code:
        authorized = has_workspace_permission(user, permission_code)
        employee_id = (request.view_args or {}).get("employee_id")
        if not authorized and permission_code.startswith("finance.") and employee_id:
            employee = Employee.query.filter_by(
                id=employee_id, organization_id=user.organization_id
            ).first()
            branch = employee.branch if employee else None
            if branch:
                authorized = has_workspace_permission(
                    user,
                    permission_code,
                    module_id=branch.module_id,
                    resource_type="branch",
                    resource_id=branch.id,
                )
        if not authorized:
            return _json_error("You do not have permission to perform this employee or payroll action.", 403)


def _employee_request_permission():
    endpoint = request.endpoint or ""
    method = request.method
    if endpoint == "employees.employees_page":
        return "people.view"
    if endpoint in {"employees.api_meta", "employees.api_modules", "employees.api_module_roles"}:
        return "people.view"
    if endpoint == "employees.api_module_units":
        return "people.view"
    if endpoint == "employees.api_people":
        return "people.view" if method == "GET" else "people.create"
    if endpoint == "employees.api_person":
        return {
            "GET": "people.view",
            "PUT": "people.edit",
            "PATCH": "people.edit",
            "DELETE": "people.delete",
        }.get(method)
    if endpoint == "employees.api_toggle_person_status":
        return "people.edit"
    if endpoint == "employees.api_payroll_settings":
        return "finance.view" if method == "GET" else "finance.edit"
    if endpoint == "employees.api_attendance":
        return "people.view" if method == "GET" else "people.edit"
    if endpoint == "employees.api_construction_contracts":
        return "construction.contracts.view"
    if endpoint == "employees.api_payment_preview":
        return "finance.view"
    if endpoint == "employees.api_payments":
        return "finance.view" if method == "GET" else "finance.create"
    if endpoint == "employees.api_create_payment_group":
        return "finance.create"
    if endpoint.startswith("employees.api_") and request.path.startswith("/employees/api/"):
        return "people.view"
    return None


def _json_api(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            return _json_error(str(exc), 400)
        except IntegrityError:
            db.session.rollback()
            return _json_error("The change conflicts with existing employee data.", 409)
        except SQLAlchemyError:
            db.session.rollback()
            from flask import current_app
            current_app.logger.exception("Employee database request failed.")
            return _json_error("Unable to complete the employee request.", 500)
    return wrapped


def _employee_query():
    return Employee.query.filter_by(
        organization_id=g.employee_organization_id
    ).filter(Employee.employment_status != "System").filter(
        and_(
            or_(Employee.user_id.is_(None), Employee.user_id != g.employee_user.id),
            or_(Employee.email.is_(None), Employee.email != g.employee_user.email),
        )
    )


def _can_view_construction_site_people(site):
    user = getattr(g, "employee_user", None)
    module = Module.query.filter_by(name="Construction").first()
    if user is None or module is None:
        return False
    return any(
        has_workspace_permission(
            user,
            code,
            module_id=module.id,
            resource_type="site",
            resource_id=site.id,
        )
        for code in ("construction.tasks.view", "people.view")
    )


def _employee_or_404(employee_id):
    employee = _employee_query().filter_by(id=employee_id).first()
    if not employee:
        abort(404)
    return employee


def _enabled_module(module_id):
    link = OrganizationModule.query.filter_by(
        organization_id=g.employee_organization_id, module_id=module_id
    ).first()
    if not link or link.status not in (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL):
        return None
    return Module.query.filter_by(id=module_id).first()


def _profile(employee):
    profile = employee.profile
    if profile:
        return profile
    branch = Branch.query.filter_by(
        id=employee.branch_id,
        organization_id=employee.organization_id,
    ).first() if employee.branch_id else None
    profile = EmployeeProfile(
        employee_id=employee.id,
        organization_id=employee.organization_id,
        module_id=branch.module_id if branch else None,
        branch_id=employee.branch_id,
        identifier=f"EMP-{employee.organization_id}-{employee.id}",
        organization_role_label="Employee",
        domain_role_label="Employee",
        employment_type="Permanent",
        payment_amount=employee.salary or 0,
        payment_frequency="Monthly",
        payment_method="Cash",
        status=(employee.employment_status or "Active").lower(),
    )
    employee.profile = profile
    db.session.flush()
    return profile


def _person_json(employee, with_history=False):
    profile = _profile(employee)
    module = Module.query.filter_by(id=profile.module_id).first() if profile.module_id else None
    branch = Branch.query.filter_by(id=profile.branch_id).first() if profile.branch_id else None
    period_start, period_end = _payment_period(profile)
    frequency_key = (profile.payment_frequency or "").strip().lower()
    frequency_key = "bi-weekly" if frequency_key == "biweekly" else frequency_key
    standard_amount = float(
        (_payroll_settings().standard_payment_amounts or {}).get(frequency_key) or 0
    )
    attendance_done = EmployeeAttendance.query.filter(
        EmployeeAttendance.organization_id == g.employee_organization_id,
        EmployeeAttendance.employee_id == employee.id,
        EmployeeAttendance.attendance_date == date.today(),
    ).first() is not None
    payment_done = EmployeePayment.query.filter(
        EmployeePayment.organization_id == g.employee_organization_id,
        EmployeePayment.employee_id == employee.id,
        EmployeePayment.period_start <= period_end,
        EmployeePayment.period_end >= period_start,
    ).first() is not None
    result = {
        "id": employee.id,
        "identifier": profile.identifier,
        "name": employee.full_name,
        "phone": employee.phone or "",
        "email": employee.email or "",
        "organization_role": profile.organization_role_label,
        "module_id": profile.module_id,
        "module_name": module.name if module else "",
        "role": profile.domain_role_label,
        "unit_id": profile.branch_id,
        "unit_name": branch.name if branch else "",
        "reports_to": profile.reports_to_id,
        "reports_to_name": profile.reports_to.full_name if profile.reports_to else "",
        "employment_type": profile.employment_type,
        "start_date": profile.start_date.isoformat() if profile.start_date else "",
        "end_date": profile.end_date.isoformat() if profile.end_date else "",
        "payment_basis": profile.payment_basis or "",
        "payment_amount": profile.payment_amount or 0,
        "effective_payment_amount": profile.payment_amount or employee.salary or standard_amount,
        "uses_organization_payment_amount": not bool(profile.payment_amount or employee.salary) and standard_amount > 0,
        "contract_credit_balance": profile.contract_credit_balance or 0,
        "payroll_credit_balance": profile.payroll_credit_balance or 0,
        "payment_frequency": profile.payment_frequency or "",
        "payment_method": profile.payment_method or "",
        "payment_day": profile.payment_day,
        "payment_account": profile.payment_account or "",
        "payment_notes": profile.payment_notes or "",
        "status": profile.status or (employee.employment_status or "Active").lower(),
        "attendance_done": attendance_done,
        "payment_done": payment_done,
        "created_at": employee.created_at.isoformat() if employee.created_at else None,
    }
    if with_history:
        payments = EmployeePayment.query.filter_by(
            organization_id=g.employee_organization_id, employee_id=employee.id
        ).order_by(EmployeePayment.paid_on.desc(), EmployeePayment.id.desc()).limit(30).all()
        attendance = EmployeeAttendance.query.filter_by(
            organization_id=g.employee_organization_id, employee_id=employee.id
        ).order_by(EmployeeAttendance.attendance_date.desc()).limit(31).all()
        result["payments"] = [
            {
                "id": payment.id,
                "period_label": payment.period_label,
                "gross_amount": payment.gross_amount,
                "net_amount": payment.net_amount,
                "payment_type": payment.payment_type,
                "period_deduction_amount": payment.period_deduction_amount,
                "contract_allocations": payment.contract_allocations or [],
                "payroll_credit_applied": payment.payroll_credit_applied,
                "overdraft_amount": payment.overdraft_amount,
                "overdraft_action": payment.overdraft_action,
                "note": payment.note,
                "paid_on": payment.paid_on.isoformat(),
                "status": payment.status,
                "payment_group_id": payment.payment_group_id,
            }
            for payment in payments
        ]
        result["attendance_summary"] = [
            {"date": row.attendance_date.isoformat(), "status": row.status}
            for row in attendance
        ]
    return result


def _parse_date(value, label):
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise ValueError(f"{label} must be a valid ISO date.")


def _payment_period(profile, today=None):
    today = today or date.today()
    frequency = (profile.payment_frequency or "Monthly").strip().lower()
    if frequency == "project completion":
        return today, today
    if frequency in {"weekly", "bi-weekly", "biweekly"}:
        week_start = today - timedelta(days=today.weekday())
        if frequency == "weekly":
            start = week_start
            end = start + timedelta(days=6)
        else:
            employment_start = profile.start_date or date(1970, 1, 5)
            anchor = employment_start - timedelta(days=employment_start.weekday())
            periods = max(0, (week_start - anchor).days // 14)
            start = anchor + timedelta(days=periods * 14)
            end = start + timedelta(days=13)
    elif frequency in {"daily", "hourly"}:
        end = today
        start = today
    elif frequency == "quarterly":
        quarter_month = ((today.month - 1) // 3) * 3 + 1
        start = date(today.year, quarter_month, 1)
        end = date(today.year, quarter_month + 2, monthrange(today.year, quarter_month + 2)[1])
    else:
        start = date(today.year, today.month, 1)
        end = date(today.year, today.month, monthrange(today.year, today.month)[1])
    return start, end


def _payroll_settings():
    settings = EmployeePayrollSettings.query.filter_by(
        organization_id=g.employee_organization_id
    ).first()
    if not settings:
        settings = EmployeePayrollSettings(organization_id=g.employee_organization_id)
        db.session.add(settings)
        db.session.flush()
    return settings


def _attendance_preview(employee, profile, start, end, ignore_rules=False):
    if (profile.payment_frequency or "").strip().lower() == "project completion":
        return {
            "period_start": date.today().isoformat(), "period_end": date.today().isoformat(),
            "period_label": "Project completion", "payment_basis": profile.payment_basis or "Contract amount",
            "payment_frequency": profile.payment_frequency, "days_expected": 0, "days_present": 0,
            "days_absent": 0, "days_leave": 0, "days_late": 0, "days_unmarked": 0,
            "gross_amount": 0, "attendance_adjustment": 0, "prior_period_deductions": 0,
            "prior_period_paid": 0, "payroll_credit_balance": float(profile.payroll_credit_balance or 0),
            "remaining_payable": 0,
            "explanation": "Contract payments are made for completed assigned activities. Attendance does not affect the amount or payment date.",
        }
    settings = _payroll_settings()
    records = EmployeeAttendance.query.filter(
        EmployeeAttendance.organization_id == g.employee_organization_id,
        EmployeeAttendance.employee_id == employee.id,
        EmployeeAttendance.attendance_date >= start,
        EmployeeAttendance.attendance_date <= end,
    ).all()
    by_date = {record.attendance_date: record.status for record in records}
    scheduled_status = (settings.unmarked_day_result or "present").lower()
    working_days = settings.working_days_per_week or 6
    count_days = (end - start).days + 1
    expected_days = 0
    counts = {status: 0 for status in ATTENDANCE_STATUSES}
    for offset in range(count_days):
        current = start + timedelta(days=offset)
        if (
            current.weekday() >= working_days
            or current > date.today()
            or (profile.start_date and current < profile.start_date)
            or (profile.end_date and current > profile.end_date)
        ):
            continue
        if current == date.today() and current not in by_date:
            continue
        expected_days += 1
        status = by_date.get(current, scheduled_status)
        if status not in counts:
            status = scheduled_status
        counts[status] += 1

    basis = (profile.payment_basis or "Salary").lower()
    frequency = (profile.payment_frequency or "Monthly").lower()
    standard_frequency = "bi-weekly" if frequency in {"bi-weekly", "biweekly"} else frequency
    settings = _payroll_settings()
    standard_amounts = settings.standard_payment_amounts or {}
    amount = float(
        profile.payment_amount
        or employee.salary
        or standard_amounts.get(standard_frequency, 0)
        or 0
    )
    if frequency == "daily":
        rules_frequency = "daily"
    elif frequency == "hourly" or "hourly" in basis:
        rules_frequency = "hourly"
    elif frequency in {"weekly", "bi-weekly", "biweekly"}:
        rules_frequency = "weekly"
    else:
        rules_frequency = "monthly"
    absent_mode = getattr(settings, f"{rules_frequency}_absent_deduction_mode")
    absent_amount = float(getattr(settings, f"{rules_frequency}_absent_deduction_amount") or 0)
    hourly = frequency == "hourly" or "hourly" in basis
    if hourly:
        gross = amount * sum(
            float(record.hours_worked or 0)
            for record in records
            if record.status in {"present", "late"}
            or (record.status == "unmarked" and float(record.hours_worked or 0) > 0)
        )
    elif frequency == "daily" or "daily" in basis:
        gross = amount * expected_days
    elif frequency in {"weekly", "bi-weekly", "biweekly"}:
        if frequency in {"bi-weekly", "biweekly"}:
            employment_start = profile.start_date or date(1970, 1, 5)
            anchor = employment_start - timedelta(days=employment_start.weekday())
            first_cycle = (start - anchor).days // 14
            last_cycle = (end - anchor).days // 14
            cycles_covered = last_cycle - first_cycle + 1
        else:
            week_start = start - timedelta(days=start.weekday())
            last_week_start = end - timedelta(days=end.weekday())
            cycles_covered = ((last_week_start - week_start).days // 7) + 1
        gross = amount * max(0, cycles_covered)
    elif frequency == "quarterly":
        start_quarter = (start.year * 4) + ((start.month - 1) // 3)
        end_quarter = (end.year * 4) + ((end.month - 1) // 3)
        gross = amount * (end_quarter - start_quarter + 1)
    else:
        months_covered = (end.year - start.year) * 12 + end.month - start.month + 1
        gross = amount * months_covered

    adjustment = 0.0
    if not ignore_rules and expected_days:
        absent_count = counts["absent"]
        if absent_mode == "fixed":
            adjustment -= absent_count * absent_amount
        adjustment -= counts["late"] * float(settings.late_deduction_amount or 0)
    prior_period_deductions = sum(
        float(payment.period_deduction_amount or 0)
        + (float(payment.deductions_total or 0) if payment.payment_type == "salary" else 0)
        for payment in EmployeePayment.query.filter(
            EmployeePayment.organization_id == g.employee_organization_id,
            EmployeePayment.employee_id == employee.id,
            EmployeePayment.period_start == start,
            EmployeePayment.period_end == end,
        ).all()
    )
    prior_period_paid = sum(
        float(payment.net_amount or 0)
        for payment in EmployeePayment.query.filter(
            EmployeePayment.organization_id == g.employee_organization_id,
            EmployeePayment.employee_id == employee.id,
            EmployeePayment.period_start == start,
            EmployeePayment.period_end == end,
            EmployeePayment.payment_type == "salary",
        ).all()
    )
    return {
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "period_label": f"{start.isoformat()} to {end.isoformat()}",
        "payment_basis": profile.payment_basis or "Salary",
        "payment_frequency": profile.payment_frequency or "Monthly",
        "days_expected": expected_days,
        "days_present": counts["present"],
        "days_absent": counts["absent"],
        "days_leave": counts["leave"],
        "days_late": counts["late"],
        "days_unmarked": counts["unmarked"],
        "gross_amount": round(max(0, gross), 2),
        "attendance_adjustment": round(adjustment, 2),
        "prior_period_deductions": round(prior_period_deductions, 2),
        "prior_period_paid": round(prior_period_paid, 2),
        "payroll_credit_balance": round(float(profile.payroll_credit_balance or 0), 2),
        "remaining_payable": round(max(0, gross + adjustment - prior_period_deductions - prior_period_paid), 2),
        "explanation": (
            "Payroll rules are ignored for this preview."
            if ignore_rules else
            f"Past unmarked days count as {scheduled_status}; future and out-of-employment dates remain unmarked and do not affect calculations."
        ),
    }


def _has_overlapping_payroll_period(employee, start, end):
    payments = EmployeePayment.query.filter(
        EmployeePayment.organization_id == g.employee_organization_id,
        EmployeePayment.employee_id == employee.id,
        EmployeePayment.period_start <= end,
        EmployeePayment.period_end >= start,
        or_(
            EmployeePayment.payment_type == "salary",
            EmployeePayment.period_deduction_amount > 0,
        ),
    ).all()
    return any(
        payment.period_start != start or payment.period_end != end
        for payment in payments
    )


@employees_bp.route("/", methods=["GET"])
def employees_page():
    organization = g.employee_user.organization
    construction_site = None
    site_key = request.args.get("construction_site", "").strip()
    if site_key:
        construction_site = ConstructionSite.query.filter(
            ConstructionSite.organization_id == g.employee_organization_id,
            ConstructionSite.archived_at.is_(None),
            or_(ConstructionSite.id == (int(site_key) if site_key.isdigit() else -1), ConstructionSite.public_id == site_key),
        ).first()
        if not construction_site:
            abort(404)
        if not _can_view_construction_site_people(construction_site):
            abort(403)
    return render_template(
        "dashboard/partials/employees.html",
        organization=organization,
        initial_module=request.args.get("module", ""),
        construction_add=request.args.get("construction_add") == "1",
        construction_site_id=construction_site.public_id if construction_site else "",
        construction_site_name=construction_site.name if construction_site else "",
        user_handoff=request.args.get("user_handoff") == "1",
        is_multi_domain=getattr(getattr(organization, "management_scope", None), "value", "") == "multi_domain",
    )


@employees_bp.route("/api/meta", methods=["GET"])
@_json_api
def api_meta():
    return jsonify({
        "status": "success",
        "data": {
            "organization_roles": ORGANIZATION_ROLES,
            "employment_types": EMPLOYMENT_TYPES,
            "payment_bases": PAYMENT_BASES,
            "payment_frequencies": PAYMENT_FREQUENCIES,
            "payment_methods": PAYMENT_METHODS,
            "deduction_types": DEDUCTION_TYPES,
            "attendance_statuses": sorted(ATTENDANCE_STATUSES),
        },
    })


@employees_bp.route("/api/modules", methods=["GET"])
@_json_api
def api_modules():
    links = OrganizationModule.query.filter_by(organization_id=g.employee_organization_id).all()
    module_ids = [
        link.module_id for link in links
        if link.status in (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
    ]
    modules = Module.query.filter(Module.id.in_(module_ids)).order_by(Module.name).all() if module_ids else []
    return jsonify({"status": "success", "data": [{"id": item.id, "name": item.name} for item in modules]})


@employees_bp.route("/api/modules/<int:module_id>/units", methods=["GET"])
@_json_api
def api_module_units(module_id):
    module = _enabled_module(module_id)
    if not module:
        return _json_error("Module is not enabled for this organization.", 404)

    # Construction keeps its project/site details in a module-specific table,
    # while employee assignments reference the shared UOMS Branch table. Keep
    # the generic unit picker working by synchronizing those sites to Branches
    # on demand, using the site's stable public ID as the bridge code.
    if module.name.strip().lower() == "construction":
        sites = ConstructionSite.query.filter_by(
            organization_id=g.employee_organization_id,
        ).all()
        branches_by_code = {
            branch.code: branch
            for branch in Branch.query.filter_by(
                organization_id=g.employee_organization_id,
                module_id=module.id,
            ).all()
            if branch.code
        }
        changed = False
        for site in sites:
            branch = branches_by_code.get(site.public_id)
            if branch is None:
                branch = Branch(
                    organization_id=g.employee_organization_id,
                    module_id=module.id,
                    code=site.public_id,
                    name=site.name,
                )
                db.session.add(branch)
                branches_by_code[site.public_id] = branch
                changed = True
            if branch.name != site.name:
                branch.name = site.name
                changed = True
            if branch.description != site.description:
                branch.description = site.description
                changed = True
            active = site.archived_at is None
            if branch.is_active != active:
                branch.is_active = active
                changed = True
        if changed:
            db.session.flush()
            db.session.commit()

    units = Branch.query.filter_by(
        organization_id=g.employee_organization_id, module_id=module_id, is_active=True
    ).order_by(Branch.name).all()
    return jsonify({"status": "success", "data": [{"id": unit.id, "name": unit.name} for unit in units]})


@employees_bp.route("/api/modules/<int:module_id>/roles", methods=["GET"])
@_json_api
def api_module_roles(module_id):
    if not _enabled_module(module_id):
        return _json_error("Module is not enabled for this organization.", 404)
    roles = Role.query.filter(
        Role.module_id == module_id,
        Role.status == RoleStatus.ACTIVE,
        or_(Role.organization_id.is_(None), Role.organization_id == g.employee_organization_id),
    ).order_by(Role.name).all()
    role_names = [role.name for role in roles]
    if not role_names:
        role_names = ["Employee"]
    if "Other / Custom Role" not in role_names:
        role_names.append("Other / Custom Role")
    return jsonify({"status": "success", "data": role_names})


@employees_bp.route("/api/people", methods=["GET", "POST"])
@_json_api
def api_people():
    if request.method == "GET":
        query = _employee_query().outerjoin(
            EmployeeProfile,
            EmployeeProfile.employee_id == Employee.id,
        )
        if request.args.get("q"):
            term = f"%{request.args['q'].strip()}%"
            query = query.filter(or_(Employee.full_name.ilike(term), Employee.email.ilike(term), Employee.phone.ilike(term)))
        if request.args.get("module_id"):
            query = query.filter(EmployeeProfile.module_id == int(request.args["module_id"]))
        if request.args.get("unit_id"):
            query = query.filter(EmployeeProfile.branch_id == int(request.args["unit_id"]))
        if request.args.get("role"):
            query = query.filter(EmployeeProfile.domain_role_label == request.args["role"])
        if request.args.get("employment_type"):
            query = query.filter(EmployeeProfile.employment_type == request.args["employment_type"])
        site_key = request.args.get("construction_site", "").strip()
        site = None
        site_employee_order = {}
        if site_key:
            site = ConstructionSite.query.filter(
                ConstructionSite.organization_id == g.employee_organization_id,
                ConstructionSite.archived_at.is_(None),
                or_(ConstructionSite.id == (int(site_key) if site_key.isdigit() else -1), ConstructionSite.public_id == site_key),
            ).first()
            if not site:
                abort(404)
            if not _can_view_construction_site_people(site):
                return _json_error("You do not have permission to view this site's employees.", 403)
            if site.foreman_employee_id:
                site_employee_order[site.foreman_employee_id] = -1
            for row in ConstructionRecord.query.filter_by(
                organization_id=g.employee_organization_id, site_id=site.id, record_type="tasks"
            ).order_by(ConstructionRecord.id).all():
                assigned_id = (row.payload or {}).get("assigned_employee_id")
                if str(assigned_id or "").isdigit():
                    site_employee_order.setdefault(int(assigned_id), row.id)
            if not site_employee_order:
                return jsonify({"status": "success", "data": []})
            query = query.filter(Employee.id.in_(site_employee_order.keys()))
        people = query.order_by(Employee.full_name).all()
        status_filter = request.args.get("status", "active").lower()
        data = [
            _person_json(person) for person in people
            if status_filter == "all" or _profile(person).status == status_filter
        ]
        if site:
            data.sort(key=lambda person: (site_employee_order.get(person["id"], 10**9), person["name"].casefold()))
        db.session.commit()
        return jsonify({"status": "success", "data": data})

    data = request.get_json(silent=True) or {}
    employee, error = _save_person(data)
    if error:
        return _json_error(error)
    db.session.commit()
    return jsonify({"status": "success", "data": _person_json(employee)}), 201


def _save_person(data, employee=None):
    name = str(data.get("name") or "").strip()
    phone = str(data.get("phone") or "").strip()
    module_id = data.get("module_id")
    role = str(data.get("role") or "").strip()
    custom_role_used = bool(data.get("custom_role_used"))
    employment_type = str(data.get("employment_type") or "").strip()
    if not name or not phone:
        return None, "Name and phone are required."
    if not module_id or not _enabled_module(int(module_id)):
        return None, "Choose a module enabled for this organization."
    if not role or len(role) > 100:
        return None, "A descriptive domain role is required."
    if role != "Other / Custom Role" and not custom_role_used:
        role_record = Role.query.filter(
            Role.module_id == int(module_id),
            Role.name == role,
            Role.status == RoleStatus.ACTIVE,
            or_(Role.organization_id.is_(None), Role.organization_id == g.employee_organization_id),
        ).first()
        if not role_record and role != "Employee":
            return None, "Choose a domain role available for the selected module."
    if not employment_type:
        return None, "Employment type is required."

    unit_id = data.get("unit_id") or None
    if unit_id:
        branch = Branch.query.filter_by(
            id=int(unit_id), organization_id=g.employee_organization_id, module_id=int(module_id), is_active=True
        ).first()
        if not branch:
            return None, "Choose an operating unit from the selected module."

    reports_to_id = data.get("reports_to") or None
    if reports_to_id and int(reports_to_id) == (employee.id if employee else None):
        return None, "An employee cannot report to themselves."
    if reports_to_id and not _employee_query().filter_by(id=int(reports_to_id)).first():
        return None, "The selected reporting employee is not in this organization."

    if employee is None:
        employee = Employee(organization_id=g.employee_organization_id)
        db.session.add(employee)
    employee.full_name = name
    employee.phone = phone
    employee.email = str(data.get("email") or "").strip() or None
    employee.branch_id = int(unit_id) if unit_id else None
    employee_status = str(
        data.get("status", employee.employment_status if employee and employee.employment_status else "active")
    ).lower()
    if employee_status not in {"active", "inactive"}:
        return None, "Employee status must be active or inactive."
    employee.employment_status = employee_status.title()
    profile = employee.profile
    if profile is None:
        profile = EmployeeProfile(
            organization_id=g.employee_organization_id,
            identifier="PENDING",
        )
        employee.profile = profile
    profile.organization_id = g.employee_organization_id
    profile.module_id = int(module_id)
    profile.branch_id = int(unit_id) if unit_id else None
    profile.organization_role_label = str(data.get("organization_role") or "Staff")
    profile.domain_role_label = role
    profile.employment_type = employment_type
    profile.reports_to_id = int(reports_to_id) if reports_to_id else None
    profile.payment_basis = str(data.get("payment_basis") or "") or None
    profile.payment_frequency = str(data.get("payment_frequency") or "") or None
    payment_amount = float(data.get("payment_amount") or 0)
    if not math.isfinite(payment_amount) or payment_amount < 0:
        return None, "Payment amount must be a valid non-negative number."
    profile.payment_amount = payment_amount
    profile.payment_method = str(data.get("payment_method") or "") or None
    profile.payment_day = int(data["payment_day"]) if data.get("payment_day") not in (None, "") else None
    profile.start_date = _parse_date(data["start_date"], "Employment start date") if data.get("start_date") else profile.start_date or date.today()
    if "end_date" in data:
        profile.end_date = _parse_date(data["end_date"], "Employment end date") if data.get("end_date") else None
    if profile.end_date and profile.start_date and profile.end_date < profile.start_date:
        return None, "Employment end date cannot be before its start date."
    if profile.payment_day is not None and not 1 <= profile.payment_day <= 31:
        return None, "Scheduled payment day must be between 1 and 31."
    if "payment_account" in data:
        profile.payment_account = str(data.get("payment_account") or "")[:150] or None
    if "payment_notes" in data:
        profile.payment_notes = str(data.get("payment_notes") or "")[:1000] or None
    profile.status = employee.employment_status.lower()
    db.session.flush()
    if profile.identifier == "PENDING":
        profile.identifier = f"EMP-{g.employee_organization_id}-{employee.id}"
    employee.salary = profile.payment_amount
    employee.payment_day = profile.payment_day
    return employee, None


@employees_bp.route("/api/people/<int:employee_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
@_json_api
def api_person(employee_id):
    employee = _employee_or_404(employee_id)
    if request.method == "GET":
        data = _person_json(employee, with_history=True)
        db.session.commit()
        return jsonify({"status": "success", "data": data})
    if request.method in {"PUT", "PATCH"}:
        data = request.get_json(silent=True) or {}
        if set(data) == {"status"}:
            status = str(data["status"]).lower()
            if status not in {"active", "inactive"}:
                return _json_error("Employee status must be active or inactive.")
            profile = _profile(employee)
            profile.status = status
            employee.employment_status = status.title()
            db.session.commit()
            return jsonify({"status": "success", "data": _person_json(employee)})
        updated, error = _save_person(data, employee)
        if error:
            return _json_error(error)
        db.session.commit()
        return jsonify({"status": "success", "data": _person_json(updated)})
    db.session.delete(employee)
    db.session.commit()
    return jsonify({"status": "success", "data": {"id": employee_id}})


@employees_bp.route("/api/people/<int:employee_id>/toggle-status", methods=["POST"])
@_json_api
def api_toggle_person_status(employee_id):
    employee = _employee_or_404(employee_id)
    profile = _profile(employee)
    profile.status = "inactive" if profile.status == "active" else "active"
    employee.employment_status = profile.status.title()
    db.session.commit()
    return jsonify({"status": "success", "data": _person_json(employee)})


@employees_bp.route("/api/payroll-settings", methods=["GET", "PUT"])
@_json_api
def api_payroll_settings():
    settings = _payroll_settings()
    if request.method == "PUT":
        data = request.get_json(silent=True) or {}
        weekday = int(data.get("payment_weekday", settings.payment_weekday))
        working_days = int(data.get("working_days_per_week", settings.working_days_per_week))
        if weekday < 0 or weekday > 6:
            return _json_error("Payment weekday must be between 0 (Monday) and 6 (Sunday).")
        if working_days not in {5, 6, 7}:
            return _json_error("Working days per week must be 5, 6, or 7.")
        unmarked = str(data.get("unmarked_day_result", settings.unmarked_day_result)).lower()
        if unmarked not in {"present", "absent", "leave"}:
            return _json_error("Payroll deduction or unmarked-day setting is invalid.")
        frequency_rules = data.get("frequency_rules")
        if frequency_rules is None:
            # Accept the previous flat request shape during a rolling frontend update.
            old_mode = str(data.get("absent_deduction_mode", "none")).lower()
            if old_mode not in {"fixed", "none"}:
                return _json_error("Choose a fixed amount or no absence deduction.")
            old_amount = float(data.get("absent_deduction_amount", 0) or 0)
            frequency_rules = {
                frequency: {"mode": old_mode, "amount": old_amount}
                for frequency in ABSENT_DEDUCTION_FREQUENCIES
            }
        if not isinstance(frequency_rules, dict):
            return _json_error("Frequency-specific absence rules are invalid.")
        validated_rules = {}
        for frequency in ABSENT_DEDUCTION_FREQUENCIES:
            rule = frequency_rules.get(frequency, {})
            if not isinstance(rule, dict):
                return _json_error(f"The {frequency} absence rule is invalid.")
            mode = str(rule.get("mode", "none")).lower()
            amount = float(rule.get("amount") or 0)
            if mode not in {"fixed", "none"}:
                return _json_error(f"The {frequency} absence rule must be fixed or no deduction.")
            if not math.isfinite(amount) or amount < 0:
                return _json_error(f"The {frequency} absence deduction must be a valid non-negative amount.")
            validated_rules[frequency] = {
                "mode": mode,
                "amount": amount if mode == "fixed" else 0,
            }
        settings.payment_weekday = weekday
        settings.working_days_per_week = working_days
        first_rule = validated_rules["daily"]
        settings.absent_deduction_mode = first_rule["mode"]
        settings.absent_deduction_amount = first_rule["amount"]
        for frequency, rule in validated_rules.items():
            setattr(settings, f"{frequency}_absent_deduction_mode", rule["mode"])
            setattr(settings, f"{frequency}_absent_deduction_amount", rule["amount"])
        late_amount = float(data.get("late_deduction_amount", settings.late_deduction_amount) or 0)
        if not math.isfinite(late_amount) or late_amount < 0:
            return _json_error("The late deduction must be a valid non-negative amount.")
        settings.late_deduction_amount = late_amount
        settings.unmarked_day_result = unmarked
        standard_payment_amounts = data.get(
            "standard_payment_amounts", settings.standard_payment_amounts or {}
        )
        if not isinstance(standard_payment_amounts, dict):
            return _json_error("Standard payment amounts must be configured by frequency.")
        validated_standard_amounts = {}
        for frequency in STANDARD_PAYMENT_FREQUENCIES:
            amount = float(standard_payment_amounts.get(frequency) or 0)
            if not math.isfinite(amount) or amount < 0:
                return _json_error(f"The {frequency} standard payment amount must be a valid non-negative amount.")
            validated_standard_amounts[frequency] = amount
        settings.standard_payment_amounts = validated_standard_amounts
        db.session.commit()
    return jsonify({"status": "success", "data": {
        "payment_weekday": settings.payment_weekday,
        "working_days_per_week": settings.working_days_per_week,
        "frequency_rules": {
            frequency: {
                "mode": getattr(settings, f"{frequency}_absent_deduction_mode"),
                "amount": getattr(settings, f"{frequency}_absent_deduction_amount"),
            }
            for frequency in ABSENT_DEDUCTION_FREQUENCIES
        },
        "absent_deduction_mode": settings.daily_absent_deduction_mode,
        "absent_deduction_amount": settings.daily_absent_deduction_amount,
        "late_deduction_amount": settings.late_deduction_amount,
        "unmarked_day_result": settings.unmarked_day_result,
        "standard_payment_amounts": {
            frequency: float((settings.standard_payment_amounts or {}).get(frequency) or 0)
            for frequency in STANDARD_PAYMENT_FREQUENCIES
        },
    }})


@employees_bp.route("/api/people/<int:employee_id>/attendance", methods=["GET", "POST"])
@_json_api
def api_attendance(employee_id):
    employee = _employee_or_404(employee_id)
    profile = _profile(employee)
    start, end = _payment_period(profile)
    if request.method == "GET":
        recorded = EmployeeAttendance.query.filter(
            EmployeeAttendance.organization_id == g.employee_organization_id,
            EmployeeAttendance.employee_id == employee.id,
            EmployeeAttendance.attendance_date >= start,
            EmployeeAttendance.attendance_date <= end,
        ).all()
        statuses = {row.attendance_date: row.status for row in recorded}
        settings = _payroll_settings()
        default_status = settings.unmarked_day_result
        days = []
        cursor = start
        while cursor <= end:
            eligible = (
                cursor <= date.today()
                and (not profile.start_date or cursor >= profile.start_date)
                and (not profile.end_date or cursor <= profile.end_date)
            )
            status = statuses.get(cursor, default_status if eligible and cursor < date.today() else "unmarked")
            days.append({
                "date": cursor.isoformat(),
                "weekday": cursor.strftime("%a"),
                "status": status,
                "recorded": cursor in statuses,
                "eligible": eligible,
                "is_today": cursor == date.today(),
                "hours_worked": next((row.hours_worked for row in recorded if row.attendance_date == cursor), 0),
            })
            cursor += timedelta(days=1)
        return jsonify({"status": "success", "data": {
            "days": days,
            "is_hourly": (profile.payment_frequency or "").lower() == "hourly" or "hourly" in (profile.payment_basis or "").lower(),
            "period_label": f"{start.strftime('%b %d, %Y')} – {end.strftime('%b %d, %Y')} ({profile.payment_frequency or 'Monthly'})",
        }})

    data = request.get_json(silent=True) or {}
    attendance_date = _parse_date(data.get("date"), "Attendance date")
    status = str(data.get("status") or "").lower()
    if status not in ATTENDANCE_STATUSES:
        return _json_error("Attendance status is invalid.")
    if attendance_date > date.today():
        return _json_error("Attendance cannot be marked for a future date.")
    if (
        (profile.start_date and attendance_date < profile.start_date)
        or (profile.end_date and attendance_date > profile.end_date)
    ):
        return _json_error("Attendance cannot be recorded outside the employee's employment dates.")
    hours_worked = float(data.get("hours_worked") or 0)
    if not math.isfinite(hours_worked) or hours_worked < 0:
        return _json_error("Hours worked must be a valid non-negative number.")
    entry = EmployeeAttendance.query.filter_by(
        organization_id=g.employee_organization_id,
        employee_id=employee.id,
        attendance_date=attendance_date,
    ).first()
    if status == "unmarked" and hours_worked == 0:
        if entry:
            db.session.delete(entry)
    elif entry:
        entry.status = status
        entry.hours_worked = hours_worked
        entry.marked_by_user_id = g.employee_user.id
    else:
        db.session.add(EmployeeAttendance(
            organization_id=g.employee_organization_id,
            employee_id=employee.id,
            attendance_date=attendance_date,
            status=status,
            hours_worked=hours_worked,
            marked_by_user_id=g.employee_user.id,
        ))
    db.session.commit()
    return jsonify({"status": "success", "data": {"date": attendance_date.isoformat(), "status": status}})


@employees_bp.route("/api/people/<int:employee_id>/payment-preview", methods=["GET"])
@_json_api
def api_payment_preview(employee_id):
    employee = _employee_or_404(employee_id)
    profile = _profile(employee)
    ignore_rules = request.args.get("ignore_rules", "").lower() in {"1", "true", "yes"}
    start, end = _payment_period(profile)
    if "period_start" in request.args or "period_end" in request.args:
        if not request.args.get("period_start") or not request.args.get("period_end"):
            return _json_error("Both payment period start and end are required.")
        start = _parse_date(request.args.get("period_start"), "Payment period start")
        end = _parse_date(request.args.get("period_end"), "Payment period end")
        if end < start:
            return _json_error("Payment period end cannot be before its start.")
        if (
            request.args.get("check_overlap", "").lower() in {"1", "true", "yes"}
            and _has_overlapping_payroll_period(employee, start, end)
        ):
            return _json_error(
                "This period overlaps a previously recorded payroll period. Select the same period to settle its remaining balance.",
                409,
            )
    return jsonify({"status": "success", "data": _attendance_preview(employee, profile, start, end, ignore_rules)})


def _activity_contract_amount(payload, default_amount):
    raw_amount = payload.get("contract_amount") if "contract_amount" in payload else payload.get("amount")
    if raw_amount in (None, ""):
        raw_amount = default_amount
    try:
        return float(raw_amount or 0)
    except (TypeError, ValueError):
        return 0


@employees_bp.route("/api/people/<int:employee_id>/construction-contracts", methods=["GET"])
@_json_api
def api_construction_contracts(employee_id):
    employee = _employee_or_404(employee_id)
    rows = ConstructionRecord.query.filter_by(
        organization_id=g.employee_organization_id, record_type="tasks"
    ).all()
    activity_parent_ids = {
        str((row.payload or {}).get("parent_id"))
        for row in rows
        if (row.payload or {}).get("parent_id")
    }
    employee_contract_amount = float(_profile(employee).payment_amount or 0)
    sites = {site.id: site for site in ConstructionSite.query.filter_by(organization_id=g.employee_organization_id).all()}
    contracts = []
    for row in rows:
        payload = row.payload or {}
        if row.public_id in activity_parent_ids:
            continue
        if str(payload.get("assigned_employee_id")) != str(employee.id) or str(payload.get("assigned_employment_type", "")).lower() != "contract":
            continue
        try:
            amount = _activity_contract_amount(payload, employee_contract_amount)
        except (TypeError, ValueError):
            amount = 0
        contracts.append({
            "id": row.public_id, "title": row.title, "status": row.status,
            "amount": amount if math.isfinite(amount) else 0,
            "site": sites[row.site_id].name if row.site_id in sites else "Construction site",
            "paid_amount": round(float(payload.get("compensation_paid_amount") or 0), 2),
            "remaining_amount": round(max(0, amount - float(payload.get("compensation_paid_amount") or 0)), 2),
            "completed": row.status == "completed",
            "terminated": bool(payload.get("contract_terminated")) or (
                row.status == "completed"
                and float(payload.get("compensation_paid_amount") or 0) >= amount > 0
            ),
            "payment_history": payload.get("compensation_history") or [],
            "paid": float(payload.get("compensation_paid_amount") or 0) >= amount > 0,
            "payment_id": payload.get("compensation_payment_id"),
        })
    contracts.sort(key=lambda item: (item["paid"], item["site"].lower(), item["title"].lower()))
    return jsonify({"status": "success", "data": contracts})


@employees_bp.route("/api/people/<int:employee_id>/payments", methods=["GET", "POST"])
@_json_api
def api_payments(employee_id):
    employee = _employee_or_404(employee_id)
    if request.method == "GET":
        payments = EmployeePayment.query.filter_by(
            organization_id=g.employee_organization_id, employee_id=employee.id
        ).order_by(EmployeePayment.paid_on.desc()).all()
        return jsonify({"status": "success", "data": [_payment_json(payment) for payment in payments]})
    data = request.get_json(silent=True) or {}
    profile = _profile(employee)
    request_id = str(data.get("request_id") or "").strip()
    if len(request_id) > 80:
        return _json_error("Payment request identifier is too long.")
    if request_id:
        previous_payment = EmployeePayment.query.filter_by(
            organization_id=g.employee_organization_id,
            employee_id=employee.id,
            request_id=request_id,
        ).first()
        if previous_payment:
            return jsonify({
                "status": "success",
                "data": _payment_json(previous_payment),
                "idempotent_replay": True,
            })
    contract_allocations = data.get("contract_allocations")
    if contract_allocations is not None:
        if not isinstance(contract_allocations, list) or not contract_allocations:
            return _json_error("Select at least one construction activity to pay.")
        selected = {}
        for item in contract_allocations:
            if not isinstance(item, dict) or not item.get("activity_id"):
                return _json_error("Every contract payment must identify an activity.")
            activity_id = str(item["activity_id"])
            amount = float(item.get("amount") or 0)
            if not math.isfinite(amount) or amount < 0:
                return _json_error("Every construction payment amount must be a valid non-negative amount.")
            if amount == 0 and data.get("apply_contract_credit") is not True:
                return _json_error("Enter a cash amount or apply available contract credit.")
            if activity_id in selected:
                return _json_error("An activity can only be selected once.")
            selected[activity_id] = {
                "amount": amount,
                "early_payment": item.get("early_payment") is True,
            }
        credit_action = str(data.get("overdraft_action") or "").lower()
        if credit_action not in {"carry_forward", "discard"}:
            return _json_error("Choose whether any overpayment should be carried forward or discarded.")
        apply_credit = data.get("apply_contract_credit") is True
        credit_balance = max(0, float(profile.contract_credit_balance or 0))
        rows = ConstructionRecord.query.filter_by(
            organization_id=g.employee_organization_id, record_type="tasks"
        ).filter(ConstructionRecord.public_id.in_(selected.keys())).all()
        if len(rows) != len(selected):
            return _json_error("One or more selected construction activities could not be found.", 409)
        all_task_rows = ConstructionRecord.query.filter_by(
            organization_id=g.employee_organization_id, record_type="tasks"
        ).all()
        parent_ids = {
            str((row.payload or {}).get("parent_id"))
            for row in all_task_rows
            if (row.payload or {}).get("parent_id")
        }
        if selected.keys() & parent_ids:
            return _json_error("Pay construction activities individually; select child activities instead of a grouped parent.", 409)

        updates = []
        total_cash = 0.0
        total_credit_used = 0.0
        total_excess = 0.0
        all_contract_value = 0.0
        for task_row in all_task_rows:
            task_payload = task_row.payload or {}
            if (
                task_row.public_id in parent_ids
                or str(task_payload.get("assigned_employee_id")) != str(employee.id)
                or str(task_payload.get("assigned_employment_type", "")).lower() != "contract"
            ):
                continue
            amount = _activity_contract_amount(task_payload, profile.payment_amount or 0)
            if math.isfinite(amount) and amount > 0:
                all_contract_value += amount
        for row in rows:
            payload = dict(row.payload or {})
            if (
                str(payload.get("assigned_employee_id")) != str(employee.id)
                or str(payload.get("assigned_employment_type", "")).lower() != "contract"
            ):
                return _json_error("A selected activity is not assigned to this employee as a contract.", 409)
            try:
                contract_amount = _activity_contract_amount(payload, profile.payment_amount or 0)
                paid_amount = float(payload.get("compensation_paid_amount") or 0)
            except (TypeError, ValueError):
                return _json_error("A selected activity has an invalid contract amount.")
            if not math.isfinite(contract_amount) or contract_amount <= 0 or not math.isfinite(paid_amount):
                return _json_error("Add a valid contract amount to each activity before paying it.")
            allocation = selected[row.public_id]
            early_payment = allocation["early_payment"]
            if row.status != "completed" and not early_payment:
                return _json_error("Incomplete activities cannot be settled. Select the explicit early-payment option if needed.", 409)
            if row.status == "completed" and early_payment:
                return _json_error("Early payment is only available for incomplete activities.", 409)
            cash_amount = allocation["amount"]
            remaining = max(0, contract_amount - paid_amount)
            credit_used = min(credit_balance, max(0, remaining - cash_amount)) if apply_credit else 0
            credit_balance -= credit_used
            excess = max(0, cash_amount + credit_used - remaining)
            total_cash += cash_amount
            total_credit_used += credit_used
            total_excess += excess
            updates.append((row, payload, contract_amount, paid_amount, cash_amount, credit_used, excess, early_payment))

        if total_cash <= 0 and total_credit_used <= 0:
            return _json_error("The selected payment would not pay any cash or apply any existing credit.")
        if total_cash > all_contract_value and data.get("confirm_total_overpayment") is not True:
            return _json_error(
                "The cash payment exceeds the total value of all assigned contracts. Review and explicitly confirm this overpayment.",
                409,
            )
        if total_excess and credit_action == "carry_forward":
            credit_balance += total_excess
        today = date.today()
        titles = ", ".join(row.title for row, *_ in updates)
        payment = EmployeePayment(
            organization_id=g.employee_organization_id, employee_id=employee.id,
            period_start=today, period_end=today, period_label="Construction contract payment",
            gross_amount=round(total_cash, 2), attendance_adjustment=0, deductions=[], deductions_total=0,
            net_amount=round(total_cash, 2), payment_type="contract", period_deduction_amount=0,
            note=("Construction contracts: " + titles)[:255], payment_method=profile.payment_method, paid_on=today,
            request_id=request_id or None,
            contract_allocations=[],
        )
        db.session.add(payment)
        db.session.flush()
        payment_rows = []
        for row, payload, contract_amount, paid_amount, cash_amount, credit_used, excess, early_payment in updates:
            new_paid = paid_amount + cash_amount + credit_used
            payload["compensation_paid_amount"] = round(new_paid, 2)
            payload["compensation_payment_id"] = payment.id if new_paid >= contract_amount else payload.get("compensation_payment_id")
            payload["contract_terminated"] = bool(row.status == "completed" and new_paid >= contract_amount)
            history = list(payload.get("compensation_history") or [])
            history.append({
                "payment_id": payment.id,
                "paid_on": today.isoformat(),
                "cash_amount": round(cash_amount, 2),
                "credit_used": round(credit_used, 2),
                "overpayment": round(excess, 2),
                "overpayment_action": credit_action if excess else None,
                "early_payment": early_payment,
            })
            payload["compensation_history"] = history
            row.payload = payload
            payment_rows.append({
                "activity_id": row.public_id,
                "activity_title": row.title,
                "cash_amount": round(cash_amount, 2),
                "credit_used": round(credit_used, 2),
                "overpayment": round(excess, 2),
                "status": row.status,
                "early_payment": early_payment,
            })
        payment.contract_allocations = payment_rows
        profile.contract_credit_balance = round(credit_balance, 2)
        db.session.commit()
        return jsonify({
            "status": "success",
            "data": _payment_json(payment),
            "contract_credit_balance": profile.contract_credit_balance,
        }), 201
    contract_ids = data.get("contract_activity_ids")
    if contract_ids is not None:
        if (profile.payment_frequency or "").strip().lower() != "project completion":
            return _json_error("Set this employee's payment frequency to Project completion first.")
        if not isinstance(contract_ids, list) or not contract_ids:
            return _json_error("Select at least one completed unpaid contract activity.")
        records = ConstructionRecord.query.filter_by(
            organization_id=g.employee_organization_id, record_type="tasks"
        ).all()
        selected = set(str(value) for value in contract_ids)
        matches = []
        for row in records:
            payload = row.payload or {}
            if row.public_id in selected:
                if str(payload.get("assigned_employee_id")) != str(employee.id) or str(payload.get("assigned_employment_type", "")).lower() != "contract":
                    return _json_error("A selected activity is not assigned to this employee as a contract.", 409)
                if row.status != "completed":
                    return _json_error("Every selected contract activity must be completed before payment.", 409)
                if payload.get("compensation_payment_id"):
                    return _json_error("A selected contract activity has already been paid.", 409)
                try:
                    contract_amount = _activity_contract_amount(payload, profile.payment_amount or 0)
                    paid_amount = float(payload.get("compensation_paid_amount") or 0)
                except (TypeError, ValueError):
                    contract_amount = paid_amount = 0
                if not math.isfinite(contract_amount) or contract_amount <= 0 or not math.isfinite(paid_amount):
                    return _json_error("Add a valid contract amount to each activity before paying it.")
                remaining_amount = max(0, contract_amount - paid_amount)
                if remaining_amount <= 0:
                    return _json_error("A selected activity has no remaining contract balance.", 409)
                matches.append((row, payload, remaining_amount))
        if len(matches) != len(selected):
            return _json_error("One or more selected contract activities could not be found.", 409)
        total = round(sum(item[2] for item in matches), 2)
        today = date.today()
        titles = ", ".join(row.title for row, _, _ in matches)
        payment = EmployeePayment(
            organization_id=g.employee_organization_id, employee_id=employee.id,
            period_start=today, period_end=today, period_label="Project completion",
            gross_amount=total, attendance_adjustment=0, deductions=[], deductions_total=0,
            net_amount=total, payment_type="contract", period_deduction_amount=0,
            note=("Construction contracts: " + titles)[:255], payment_method=profile.payment_method, paid_on=today,
            request_id=request_id or None,
        )
        db.session.add(payment)
        db.session.flush()
        for row, payload, amount in matches:
            paid_amount = float(payload.get("compensation_paid_amount") or 0)
            payload["compensation_paid_amount"] = round(paid_amount + amount, 2)
            payload["compensation_payment_id"] = payment.id
            payload["contract_terminated"] = True
            payload["compensated_at"] = today.isoformat()
            history = list(payload.get("compensation_history") or [])
            history.append({
                "payment_id": payment.id,
                "paid_on": today.isoformat(),
                "cash_amount": round(amount, 2),
                "credit_used": 0,
                "overpayment": 0,
                "overpayment_action": None,
                "early_payment": False,
            })
            payload["compensation_history"] = history
            row.payload = payload
        db.session.commit()
        return jsonify({"status": "success", "data": _payment_json(payment), "contract_activity_ids": list(selected)}), 201
    start = _parse_date(data.get("period_start"), "Payment period start")
    end = _parse_date(data.get("period_end"), "Payment period end")
    if end < start:
        return _json_error("Payment period end cannot be before its start.")
    payment_type = str(data.get("payment_type") or "salary").strip().lower()
    if payment_type not in {"salary", "advance", "award", "loan"}:
        return _json_error("Payment type must be salary, advance, award, or loan.")
    if (
        (payment_type == "salary" or bool(data.get("deduct_from_period")))
        and _has_overlapping_payroll_period(employee, start, end)
    ):
        return _json_error(
            "This period overlaps a previously recorded payroll period. Select the same period to settle its remaining balance.",
            409,
        )
    preview = _attendance_preview(employee, profile, start, end, bool(data.get("ignore_rules")))
    deductions = _validate_deductions(data.get("deductions") or [])
    deduction_total = sum(item["amount"] for item in deductions)
    period_payable = max(
        0,
        preview["gross_amount"]
        + preview["attendance_adjustment"]
        - preview["prior_period_deductions"],
    )
    period_deduction = 0.0
    payroll_credit_applied = 0.0
    overdraft_amount = 0.0
    overdraft_action = None
    if payment_type == "salary":
        outstanding = max(0, period_payable - preview["prior_period_paid"])
        if deduction_total > outstanding:
            return _json_error("Other deductions cannot exceed the remaining amount due for this period.")
        default_cash_amount = max(0, outstanding - deduction_total)
        net = float(data.get("amount_paid")) if data.get("amount_paid") not in (None, "") else default_cash_amount
        if not math.isfinite(net) or net < 0:
            return _json_error("The salary payment amount must be a valid non-negative number.")
        if data.get("apply_payroll_credit") is True:
            payroll_credit_applied = min(
                float(profile.payroll_credit_balance or 0),
                max(0, outstanding - deduction_total - net),
            )
        remaining_after_credit = max(0, outstanding - deduction_total - payroll_credit_applied)
        overdraft_amount = max(0, net - remaining_after_credit)
        if overdraft_amount:
            overdraft_action = str(data.get("overdraft_action") or "").lower()
            if overdraft_action not in {"carry_forward", "discard"}:
                return _json_error("Choose whether the salary overpayment should be carried forward or discarded.")
            if overdraft_action == "carry_forward":
                profile.payroll_credit_balance = round(
                    float(profile.payroll_credit_balance or 0) + overdraft_amount,
                    2,
                )
        if net <= 0 and payroll_credit_applied <= 0:
            return _json_error("Enter an amount greater than zero or apply available payroll credit.")
        if payroll_credit_applied:
            profile.payroll_credit_balance = round(
                max(0, float(profile.payroll_credit_balance or 0) - payroll_credit_applied),
                2,
            )
    else:
        net = float(data.get("amount_paid") or 0)
        if not math.isfinite(net) or net <= 0:
            return _json_error("Enter a valid amount greater than zero.")
        deduct_from_period = bool(data.get("deduct_from_period"))
        if deduct_from_period:
            remaining_period_payable = max(0, period_payable - preview["prior_period_paid"])
            if net > remaining_period_payable:
                return _json_error("The period deduction cannot exceed the remaining payable amount.")
            period_deduction = net
    payment = EmployeePayment(
        organization_id=g.employee_organization_id,
        employee_id=employee.id,
        period_start=start,
        period_end=end,
        period_label=str(data.get("period_label") or preview["period_label"]),
        gross_amount=preview["gross_amount"],
        attendance_adjustment=preview["attendance_adjustment"],
        deductions=deductions,
        deductions_total=deduction_total,
        net_amount=net,
        payment_type=payment_type,
        period_deduction_amount=period_deduction,
        payroll_credit_applied=payroll_credit_applied,
        overdraft_amount=round(overdraft_amount, 2),
        overdraft_action=overdraft_action,
        note=str(data.get("note") or "")[:255] or None,
        payment_method=profile.payment_method,
        paid_on=date.today(),
        request_id=request_id or None,
    )
    db.session.add(payment)
    db.session.commit()
    return jsonify({"status": "success", "data": _payment_json(payment)}), 201


def _validate_deductions(deductions):
    if not isinstance(deductions, list):
        raise ValueError("Deductions must be a list.")
    validated = []
    for deduction in deductions:
        amount = float(deduction.get("amount") or 0)
        if not math.isfinite(amount) or amount < 0:
            raise ValueError("Deduction amounts must be valid non-negative numbers.")
        if amount:
            validated.append({
                "type": str(deduction.get("type") or "Other")[:50],
                "amount": amount,
                "note": str(deduction.get("note") or "")[:255],
            })
    return validated


def _payment_json(payment):
    return {
        "id": payment.id,
        "employee_id": payment.employee_id,
        "period_start": payment.period_start.isoformat(),
        "period_end": payment.period_end.isoformat(),
        "period_label": payment.period_label,
        "gross_amount": payment.gross_amount,
        "attendance_adjustment": payment.attendance_adjustment,
        "deductions": payment.deductions or [],
        "deductions_total": payment.deductions_total,
        "net_amount": payment.net_amount,
        "payment_type": payment.payment_type,
        "period_deduction_amount": payment.period_deduction_amount,
        "request_id": payment.request_id,
        "contract_allocations": payment.contract_allocations or [],
        "payroll_credit_applied": payment.payroll_credit_applied,
        "overdraft_amount": payment.overdraft_amount,
        "overdraft_action": payment.overdraft_action,
        "note": payment.note,
        "payment_method": payment.payment_method,
        "payment_group_id": payment.payment_group_id,
        "status": payment.status,
        "paid_on": payment.paid_on.isoformat(),
    }


@employees_bp.route("/api/payment-groups", methods=["POST"])
@_json_api
def api_create_payment_group():
    data = request.get_json(silent=True) or {}
    raw_ids = data.get("employee_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        return _json_error("Select at least one employee for a group payment.")
    employee_ids = list(dict.fromkeys(int(value) for value in raw_ids))
    employees = _employee_query().filter(Employee.id.in_(employee_ids)).all()
    if len(employees) != len(employee_ids):
        return _json_error("One or more selected employees do not belong to this organization.", 404)
    start = _parse_date(data.get("period_start"), "Payment period start")
    end = _parse_date(data.get("period_end"), "Payment period end")
    if end < start:
        return _json_error("Payment period end cannot be before its start.")
    coordinator_id = int(data["coordinator_employee_id"]) if data.get("coordinator_employee_id") else None
    if coordinator_id not in employee_ids and coordinator_id is not None:
        return _json_error("The cash coordinator must be part of the selected group.")
    method = str(data.get("payment_method") or "Cash")
    if method != "Cash":
        return _json_error("Group payouts are recorded as cash payments.")

    group = EmployeePaymentGroup(
        organization_id=g.employee_organization_id,
        coordinator_employee_id=coordinator_id,
        period_start=start,
        period_end=end,
        total_amount=0,
        payment_method="Cash",
        cash_note_value=max(0, int(data.get("cash_note_value") or 0)),
        notes=str(data.get("notes") or "")[:255],
    )
    db.session.add(group)
    db.session.flush()
    results = []
    total = 0
    for employee in employees:
        profile = _profile(employee)
        expected_start, expected_end = _payment_period(profile)
        if (expected_start, expected_end) != (start, end):
            raise ValueError(
                f"{employee.full_name} has a different payroll period; group payouts require matching pay periods."
            )
        if EmployeePayment.query.filter(
            EmployeePayment.organization_id == g.employee_organization_id,
            EmployeePayment.employee_id == employee.id,
            EmployeePayment.period_start <= end,
            EmployeePayment.period_end >= start,
            EmployeePayment.payment_type == "salary",
        ).first():
            raise ValueError(f"{employee.full_name} already has a payment recorded for this period.")
        preview = _attendance_preview(employee, profile, start, end, bool(data.get("ignore_rules")))
        net = max(
            0,
            preview["gross_amount"]
            + preview["attendance_adjustment"]
            - preview["prior_period_deductions"],
        )
        payment = EmployeePayment(
            organization_id=g.employee_organization_id,
            employee_id=employee.id,
            period_start=start,
            period_end=end,
            period_label=f"{start.isoformat()} to {end.isoformat()}",
            gross_amount=preview["gross_amount"],
            attendance_adjustment=preview["attendance_adjustment"],
            deductions=[],
            deductions_total=0,
            net_amount=net,
            payment_method="Cash",
            payment_group_id=group.id,
            paid_on=date.today(),
        )
        db.session.add(payment)
        total += net
        results.append({"employee_id": employee.id, "employee_name": employee.full_name, "amount": net})
    group.total_amount = total
    db.session.commit()
    note_value = group.cash_note_value
    return jsonify({"status": "success", "data": {
        "id": group.id,
        "total_amount": total,
        "employee_payments": results,
        "cash_note_value": note_value,
        "full_cash_notes": int(total // note_value) if note_value else None,
        "cash_remainder": round(total % note_value, 2) if note_value else None,
        "coordinator_employee_id": coordinator_id,
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
    }}), 201
