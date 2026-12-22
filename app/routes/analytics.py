"""Organization-scoped analytics built from persisted module records."""

from collections import defaultdict
from calendar import monthrange
from datetime import date, datetime, timedelta
import math

from flask import Blueprint, current_app, jsonify, render_template, request, session
from sqlalchemy import func
from app.models.core.organization_modules import ModuleSubscriptionStatus, OrganizationModule
from app.models.core.organizations import Organization
from app.models.core.employee_roles import EmployeeRoleStatus
from app.models.core.permission_overrides import PermissionOverrideEffect
from app.models.core.permissions import Permission
from app.models.core.roles import RoleStatus
from app.models.core.users import AccountStatus, User
from app.models.core.employee_payment import EmployeePayment
from app.models.core.employees import Employee
from app.models.core.branches import Branch
from app.models.core.modules import Module
from app.models.modules.construction.projects import ConstructionRecord, ConstructionSite
from app.models.modules.construction.procurement import ConstructionProcurementRecord
from app.models.modules.property.leases import PropertyLease
from app.models.modules.property.maintenance import PropertyMaintenance
from app.models.modules.property.properties import Property
from app.models.modules.property.policies import PropertyLeasePolicySnapshot, PropertyPolicy
from app.models.modules.property.property_expenses import PropertyExpense
from app.models.modules.property.expense_allocation import (
    expense_amount_per_lease,
    expense_applies_to_unit,
    expense_lease_count,
    expense_monthly_amount_per_lease,
    period_window,
)
from app.models.modules.property.rent_payments import PropertyRentPayment
from app.models.modules.property.units import PropertyUnit
from app.models.modules.retail.entities import RetailCustomerBranch, RetailProduct, RetailSale
from app.security.workspace_permissions import (
    account_accessible_module_ids,
    has_workspace_permission,
    is_initial_workspace_owner,
    single_account_module_id,
)


analytics_bp = Blueprint(
    "analytics",
    __name__,
    static_folder="../static/analytics",
    template_folder="../templates",
)

_RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90, "12m": 365}
_CLOSED_MAINTENANCE_STATUSES = {"completed", "closed", "resolved", "cancelled"}
_CLOSED_PROCUREMENT_STATUSES = {"completed", "delivered", "cancelled", "rejected", "abandoned"}
_CONSTRUCTION_ISSUE_TYPES = {"issues", "risks", "safety-incidents", "defects"}
_PROVIDERS = {"property", "construction", "retail"}


def _request_context():
    email = session.get("email")
    if not email:
        return None, (jsonify({"error": "Sign in to access analytics."}), 401)

    user = User.query.filter_by(email=email).first()
    if (
        user is None
        or user.organization_id is None
        or user.account_status != AccountStatus.ACTIVE
    ):
        return None, (jsonify({"error": "A signed-in organization user is required."}), 403)

    organization = Organization.query.filter_by(id=user.organization_id).first()
    if organization is None:
        return None, (jsonify({"error": "The user's organization could not be found."}), 403)
    return (user, organization), None


def user_can_view_analytics(user):
    if is_initial_workspace_owner(user):
        return has_workspace_permission(user, "analytics.view")
    # Guest accounts only receive analytics for the single account domain
    # selected below. The module-level permission check in
    # _analytics_modules_for_user also prevents broad summaries from exposing
    # records where the user has only resource-scoped access.
    return bool(_analytics_modules_for_user(user, user.organization_id))


def _domain_for_module(name):
    normalized = (name or "").strip().lower()
    if "construct" in normalized:
        return "construction"
    if "property" in normalized or "real estate" in normalized:
        return "property"
    if "retail" in normalized or "commerce" in normalized:
        return "retail"
    return None


def _enabled_modules(organization_id):
    # An organization's enrollment is the workspace-level source of truth.
    # The global catalog status is used by module availability/setup flows and
    # can remain DISABLED even when an existing organization has an active
    # trial or paid enrollment, so it must not hide enrolled analytics domains.
    enabled_statuses = (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
    rows = (
        OrganizationModule.query
        .join(OrganizationModule.module)
        .filter(
            OrganizationModule.organization_id == organization_id,
            OrganizationModule.status.in_(enabled_statuses),
        )
        .order_by(OrganizationModule.module_id)
        .all()
    )
    modules = []
    seen_module_ids = set()
    for row in rows:
        if row.module.id in seen_module_ids:
            continue
        seen_module_ids.add(row.module.id)
        domain = _domain_for_module(row.module.name)
        modules.append({
            "id": row.module.id,
            "name": row.module.name,
            "domain": domain,
            "supported": domain in _PROVIDERS,
        })
    return modules


def _analytics_modules_for_user(user, organization_id):
    enabled_modules = _enabled_modules(organization_id)
    modules = [
        module for module in enabled_modules
        if has_workspace_permission(
            user,
            "analytics.view",
            module_id=module["id"],
        )
    ]
    if is_initial_workspace_owner(user):
        return modules

    account_module_ids = account_accessible_module_ids(
        user,
        [module["id"] for module in enabled_modules],
    )

    selected_id = single_account_module_id(
        user,
        account_module_ids or [module["id"] for module in modules],
    )
    return [module for module in modules if module["id"] == selected_id]


def _date_window():
    range_key = request.args.get("range", "30d")
    days = _RANGE_DAYS.get(range_key)
    if days is None:
        return None, (jsonify({"error": "Unsupported date range."}), 400)
    end = date.today() + timedelta(days=1)
    start = end - timedelta(days=days)
    return (range_key, start, end), None


def _number(value):
    if value is None or isinstance(value, bool):
        return 0.0
    try:
        result = float(value)
    except (TypeError, ValueError):
        current_app.logger.warning("Skipping a non-numeric value in analytics aggregation.")
        return 0.0
    if not math.isfinite(result):
        current_app.logger.warning("Skipping a non-finite value in analytics aggregation.")
        return 0.0
    return result


def _record_amount(payload):
    payload = payload if isinstance(payload, dict) else {}
    return _number(payload.get("amount", payload.get("total")))


def _record_date(row):
    payload = row.payload if isinstance(row.payload, dict) else {}
    value = payload.get("date") or payload.get("expense_date") or payload.get("order_date")
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            current_app.logger.warning(
                "Using the recorded creation date for a construction transaction with an invalid date."
            )
    return row.created_at.date()


def _monthly_rate(amount, frequency):
    multiplier = {
        "weekly": 52 / 12,
        "monthly": 1,
        "quarterly": 1 / 3,
        "annually": 1 / 12,
        "annual": 1 / 12,
    }.get((frequency or "monthly").strip().lower(), 1)
    return _number(amount) * multiplier


def _month_windows(start, end):
    cursor = start.replace(day=1)
    while cursor < end:
        next_month = date(
            cursor.year + (1 if cursor.month == 12 else 0),
            1 if cursor.month == 12 else cursor.month + 1,
            1,
        )
        yield cursor, next_month
        cursor = next_month


def _expense_applies_to_lease(expense, lease):
    return lease.unit is not None and expense_applies_to_unit(expense, lease.unit)


def _lease_period_for_date(value, frequency):
    if frequency == "Daily":
        return value.isoformat()
    if frequency == "Weekly":
        week = value.isocalendar()
        return f"{week.year}-W{week.week:02d}"
    if frequency == "Quarterly":
        return f"Q{(value.month - 1) // 3 + 1} {value.year}"
    if frequency == "Annually":
        return str(value.year)
    return value.strftime("%B %Y")


def _period_due_date(period_start, frequency, configuration, lease):
    schedule = configuration.get("rent_schedule", {}) if isinstance(configuration, dict) else {}
    if frequency == "Daily":
        return period_start
    if frequency == "Weekly":
        week_start = period_start - timedelta(days=period_start.weekday())
        return week_start + timedelta(days=int(schedule.get("due_weekday", 0)))
    year = period_start.year
    month = int(schedule.get("due_month", 1)) if frequency == "Annually" else period_start.month
    due_day = int(schedule.get("due_day", lease.payment_due_day or 5))
    return date(year, month, min(due_day, monthrange(year, month)[1]))


def _property_data(organization_id, start, end, property_id=None):
    properties_query = Property.query.filter(Property.organization_id == organization_id)
    if property_id is not None:
        properties_query = properties_query.filter(Property.id == property_id)
    properties = properties_query.order_by(Property.name).all()
    if property_id is not None and not properties:
        return None

    property_ids = [item.id for item in properties]
    units = (
        PropertyUnit.query.filter(PropertyUnit.property_id.in_(property_ids)).all()
        if property_ids else []
    )
    unit_count = len(units)
    occupied = sum(1 for unit in units if (unit.status or "").lower() == "occupied")
    leases = (
        PropertyLease.query.filter(PropertyLease.property_id.in_(property_ids)).all()
        if property_ids else []
    )
    active_leases = [
        lease for lease in leases
        if (lease.status or "").strip().lower() in {"active", "expiring_soon"}
    ]
    active_tenants = len({lease.tenant_id for lease in active_leases})
    maintenance = (
        PropertyMaintenance.query.filter(
            PropertyMaintenance.property_id.in_(property_ids),
        ).all()
        if property_ids else []
    )
    open_maintenance = sum(
        1 for row in maintenance
        if (row.status or "").strip().lower() not in _CLOSED_MAINTENANCE_STATUSES
    )

    lease_ids = [lease.id for lease in leases]
    all_payments = (
        PropertyRentPayment.query.filter(
            PropertyRentPayment.lease_id.in_(lease_ids),
            PropertyRentPayment.payment_date < end,
        ).all()
        if lease_ids else []
    )
    rent_payments = [payment for payment in all_payments if (payment.payment_type or "rent") == "rent"]
    period_rent_payments = [payment for payment in rent_payments if start <= payment.payment_date < end]
    period_other_payments = [
        payment for payment in all_payments
        if (payment.payment_type or "rent") not in {"rent", "deposit"}
        and start <= payment.payment_date < end
    ]
    period_deposit_payments = [
        payment for payment in all_payments
        if payment.payment_type == "deposit" and start <= payment.payment_date < end
    ]
    expenses = (
        PropertyExpense.query.filter(PropertyExpense.property_id.in_(property_ids)).all()
        if property_ids else []
    )
    period_expenses = [item for item in expenses if start <= item.expense_date < end]
    unit_by_id = {unit.id: unit for unit in units}
    report_months = list(_month_windows(start, end))
    expense_lease_counts = {}
    for expense in expenses:
        for month_start, month_end in report_months:
            expense_lease_counts[(expense.id, month_start)] = expense_lease_count(
                expense, leases, lambda lease: unit_by_id.get(lease.unit_id),
                month_start, month_end,
            )
    collected = sum(_number(item.amount) for item in period_rent_payments)
    other_collected = sum(_number(item.amount) for item in period_other_payments)
    deposit_collected = sum(_number(item.amount) for item in period_deposit_payments)
    property_payments = defaultdict(float)
    property_other_payments = defaultdict(float)
    property_deposit_payments = defaultdict(float)
    property_late_penalties_assessed = defaultdict(float)
    lease_property_ids = {lease.id: lease.property_id for lease in leases}
    paid_by_period = defaultdict(float)
    credits_by_lease = defaultdict(float)
    monthly = defaultdict(lambda: {
        "expected": 0.0, "collected": 0.0, "expenses": 0.0,
        "rent": 0.0, "service_charge": 0.0, "allocated_expenses": 0.0,
        "deposits": 0.0, "late_penalties": 0.0, "deposits_collected": 0.0,
    })
    for payment in all_payments:
        if (payment.payment_type or "rent") == "rent":
            paid_by_period[(payment.lease_id, payment.period)] += _number(payment.applied_amount)
        credits_by_lease[payment.lease_id] += (
            _number(payment.credit_issued) - _number(payment.credit_used)
            - _number(payment.credit_refunded)
        )
    for payment in period_rent_payments:
        received = _number(payment.amount)
        monthly[payment.payment_date.strftime("%Y-%m")]["collected"] += received
        property_payments[lease_property_ids[payment.lease_id]] += received
        if not payment.late_fee_waived:
            property_late_penalties_assessed[lease_property_ids[payment.lease_id]] += _number(payment.late_fee_amount)
    for payment in period_other_payments:
        property_other_payments[lease_property_ids[payment.lease_id]] += _number(payment.amount)
    for payment in period_deposit_payments:
        property_deposit_payments[lease_property_ids[payment.lease_id]] += _number(payment.amount)
        monthly[payment.payment_date.strftime("%Y-%m")]["deposits_collected"] += _number(payment.amount)

    property_expenses = defaultdict(float)
    for expense in period_expenses:
        cost = _number(expense.amount)
        property_expenses[expense.property_id] += cost
        monthly[expense.expense_date.strftime("%Y-%m")]["expenses"] += cost

    # Employee payouts are real expenses in Finance. Include payments assigned
    # to the Property Management module here, and attribute branch-scoped staff
    # to their property so the module analytics agree with the finance ledger.
    property_module = next(
        (module for module in Module.query.order_by(Module.id).all()
         if _domain_for_module(module.name) == "property"),
        None,
    )
    branch_to_property = {prop.branch_id: prop.id for prop in properties}
    payroll_expenses_by_property = defaultdict(float)
    organization_payroll_expenses = 0.0
    if property_module is not None:
        payroll = EmployeePayment.query.filter(
            EmployeePayment.organization_id == organization_id,
            EmployeePayment.status.in_(("paid", "completed", "recorded")),
            EmployeePayment.paid_on >= start,
            EmployeePayment.paid_on < end,
        ).all()
        for payment in payroll:
            employee = payment.employee
            if employee is None:
                continue
            profile = employee.profile
            branch_id = (profile.branch_id if profile else None) or employee.branch_id
            branch = employee.branch
            module_id = (profile.module_id if profile else None) or (branch.module_id if branch else None)
            if module_id != property_module.id:
                continue
            if branch and (
                branch.organization_id != organization_id
                or branch.module_id != property_module.id
            ):
                branch_id = None
            amount = _number(payment.net_amount)
            property_for_employee = branch_to_property.get(branch_id)
            if property_for_employee is not None:
                payroll_expenses_by_property[property_for_employee] += amount
            elif property_id is None:
                organization_payroll_expenses += amount
            monthly[payment.paid_on.strftime("%Y-%m")]["expenses"] += amount

    spent = sum(_number(item.amount) for item in period_expenses)
    spent += organization_payroll_expenses + sum(payroll_expenses_by_property.values())

    property_expected = defaultdict(float)
    property_rent_expected = defaultdict(float)
    property_service_expected = defaultdict(float)
    property_allocated_expenses_expected = defaultdict(float)
    property_deposit_expected = defaultdict(float)
    property_penalties_expected = defaultdict(float)
    policies = {
        row.property_id: row.configuration or {}
        for row in PropertyPolicy.query.filter(PropertyPolicy.property_id.in_(property_ids)).all()
    } if property_ids else {}
    active_leases = [
        lease for lease in leases
        if (lease.status or "").strip().lower() in {
            "active", "expiring_soon", "expired", "terminated", "renewed"
        }
        and lease.start_date < end
        and (lease.end_date is None or lease.end_date >= start)
    ]
    snapshots = {
        row.lease_id: row for row in PropertyLeasePolicySnapshot.query.filter(
            PropertyLeasePolicySnapshot.lease_id.in_(lease_ids)
        ).all()
    } if lease_ids else {}
    for lease in active_leases:
        lease_start = max(start, lease.start_date)
        lease_end = min(end, lease.end_date + timedelta(days=1) if lease.end_date else end)
        if lease_start >= lease_end:
            continue
        monthly_rent = _monthly_rate(lease.rent, lease.payment_frequency)
        monthly_service_charge = _monthly_rate(lease.service_charge, lease.payment_frequency)
        for month_start, month_end in _month_windows(lease_start, lease_end):
            overlap_start = max(lease_start, month_start)
            overlap_end = min(lease_end, month_end)
            days_in_month = (month_end - month_start).days
            prorate = (overlap_end - overlap_start).days / days_in_month
            rent_expected = monthly_rent * prorate
            snapshot = snapshots.get(lease.id)
            lease_configuration = (
                snapshot.configuration_snapshot
                if snapshot and isinstance(snapshot.configuration_snapshot, dict)
                else {}
            )
            if (
                snapshot and not lease_configuration.get("legacy_terms_snapshot")
                and lease_configuration.get("mid_month_rent", {}).get("normal_rent_starts", "next_period") == "next_period"
                and month_start <= lease.start_date < month_end
            ):
                rent_expected = _number(snapshot.first_month_rent_due) * prorate
            service_expected = monthly_service_charge * prorate
            allocated_expenses_expected = 0.0
            for expense in expenses:
                if not _expense_applies_to_lease(expense, lease):
                    continue
                lease_count = expense_lease_counts.get((expense.id, month_start), 0)
                if expense.recurring:
                    allocated_expenses_expected += expense_monthly_amount_per_lease(expense, lease_count) * prorate
                elif overlap_start <= expense.expense_date < overlap_end:
                    allocated_expenses_expected += expense_amount_per_lease(expense, lease_count)
            expected = rent_expected + service_expected + allocated_expenses_expected
            month_label = month_start.strftime("%Y-%m")
            monthly[month_label]["expected"] += expected
            monthly[month_label]["rent"] += rent_expected
            monthly[month_label]["service_charge"] += service_expected
            monthly[month_label]["allocated_expenses"] += allocated_expenses_expected
            property_rent_expected[lease.property_id] += rent_expected
            property_service_expected[lease.property_id] += service_expected
            property_allocated_expenses_expected[lease.property_id] += allocated_expenses_expected
            property_expected[lease.property_id] += expected

    # Deposits are due once per lease, on the agreed move-in date or deadline.
    # Keep them in the gross obligation total, but show them separately because
    # refundable deposits are liabilities rather than rental income.
    for lease in leases:
        snapshot = snapshots.get(lease.id)
        configuration = (
            snapshot.configuration_snapshot
            if snapshot and isinstance(snapshot.configuration_snapshot, dict)
            else policies.get(lease.property_id, {})
        )
        deposit_policy = configuration.get("deposit", {}) if isinstance(configuration, dict) else {}
        if not isinstance(deposit_policy, dict):
            deposit_policy = {}
        deposit_due = _number(snapshot.deposit_due if snapshot else lease.deposit)
        if deposit_due <= 0 or lease.start_date >= end:
            continue
        try:
            deposit_deadline = int(deposit_policy.get("deadline_days", 0) or 0)
        except (TypeError, ValueError, OverflowError):
            deposit_deadline = 0
        deposit_due_date = (
            lease.start_date + timedelta(days=max(deposit_deadline, 0))
            if deposit_policy.get("due_timing") == "within_days"
            else lease.start_date
        )
        if start <= deposit_due_date < end:
            month_label = deposit_due_date.strftime("%Y-%m")
            property_deposit_expected[lease.property_id] += deposit_due
            property_expected[lease.property_id] += deposit_due
            monthly[month_label]["deposits"] += deposit_due
            monthly[month_label]["expected"] += deposit_due

    # Use the lease ledger for outstanding rent instead of subtracting one
    # tenant's surplus from another tenant's arrears. Include unpaid periods
    # through the report's final day and the agreed shared expense charges.
    as_of = end - timedelta(days=1)
    outstanding_by_property = defaultdict(float)
    active_as_of = [
        lease for lease in leases
        if (lease.status or "").strip().lower() in {"active", "expiring_soon"}
        and lease.start_date <= as_of
        and (lease.end_date is None or lease.end_date >= as_of)
    ]
    active_as_of_ids = {lease.id for lease in active_as_of}
    deposit_balance_by_property = defaultdict(float)
    for lease in active_as_of:
        snapshot = snapshots.get(lease.id)
        deposit_due_amount = _number(snapshot.deposit_due if snapshot else lease.deposit)
        if deposit_due_amount <= 0:
            continue
        configuration = (
            snapshot.configuration_snapshot
            if snapshot and isinstance(snapshot.configuration_snapshot, dict)
            else policies.get(lease.property_id, {})
        )
        deposit_policy = configuration.get("deposit", {}) if isinstance(configuration, dict) else {}
        if not isinstance(deposit_policy, dict):
            deposit_policy = {}
        try:
            deadline_days = int(deposit_policy.get("deadline_days", 0) or 0)
        except (TypeError, ValueError, OverflowError):
            deadline_days = 0
        deposit_due_date = (
            lease.start_date + timedelta(days=max(deadline_days, 0))
            if deposit_policy.get("due_timing") == "within_days"
            else lease.start_date
        )
        if deposit_due_date > as_of:
            continue
        deposit_paid_to_date = sum(
            _number(payment.applied_amount)
            for payment in all_payments
            if payment.lease_id == lease.id and payment.payment_type == "deposit"
        )
        deposit_balance_by_property[lease.property_id] += max(
            deposit_due_amount - deposit_paid_to_date, 0.0
        )
    monthly_arrears_windows = {}
    for lease in active_as_of:
        if (lease.payment_frequency or "Monthly") == "Monthly":
            for month_start, month_end in _month_windows(
                lease.start_date, as_of + timedelta(days=1)
            ):
                monthly_arrears_windows[month_start] = month_end
    for expense in expenses:
        for month_start, month_end in monthly_arrears_windows.items():
            key = (expense.id, month_start)
            if key not in expense_lease_counts:
                expense_lease_counts[key] = expense_lease_count(
                    expense, leases, lambda lease: unit_by_id.get(lease.unit_id),
                    month_start, month_end,
                )

    fee_rows_by_lease_period = defaultdict(list)
    for payment in rent_payments:
        if payment.late_fee_amount or payment.late_fee_waived:
            fee_rows_by_lease_period[(payment.lease_id, payment.period)].append(payment)

    for lease in leases:
        if lease.id not in active_as_of_ids:
            continue
        frequency = lease.payment_frequency or "Monthly"
        snapshot = snapshots.get(lease.id)
        configuration = (
            snapshot.configuration_snapshot
            if snapshot and isinstance(snapshot.configuration_snapshot, dict)
            else policies.get(lease.property_id, {})
        )
        late_policy = configuration.get("late_payment", {}) if isinstance(configuration, dict) else {}
        if not isinstance(late_policy, dict):
            late_policy = {}
        if frequency == "Monthly":
            billing_windows = list(_month_windows(lease.start_date, as_of + timedelta(days=1)))
        else:
            current_period = _lease_period_for_date(as_of, frequency)
            billing_windows = [period_window(current_period, frequency, as_of)]
        lease_outstanding = 0.0
        for period_start, period_end in billing_windows:
            if period_start > as_of:
                continue
            period = _lease_period_for_date(period_start, frequency)
            rent_due = _number(lease.rent)
            first_period = _lease_period_for_date(lease.start_date, frequency) == period
            mid_month = configuration.get("mid_month_rent", {}) if isinstance(configuration, dict) else {}
            if (
                first_period and snapshot and not configuration.get("legacy_terms_snapshot")
                and mid_month.get("normal_rent_starts", "next_period") == "next_period"
            ):
                rent_due = _number(snapshot.first_month_rent_due)
            service_due = _number(lease.service_charge)
            expense_due = 0.0
            for expense in expenses:
                if not _expense_applies_to_lease(expense, lease):
                    continue
                count_key = (expense.id, frequency, period_start)
                report_key = (expense.id, period_start)
                if count_key in expense_lease_counts:
                    lease_count = expense_lease_counts[count_key]
                elif frequency == "Monthly" and report_key in expense_lease_counts:
                    lease_count = expense_lease_counts[report_key]
                else:
                    lease_count = expense_lease_count(
                        expense, leases, lambda other_lease: unit_by_id.get(other_lease.unit_id),
                        period_start, period_end,
                    )
                    expense_lease_counts[count_key] = lease_count
                if expense.recurring:
                    expense_due += expense_monthly_amount_per_lease(expense, lease_count) * {
                        "Daily": 12 / 365, "Weekly": 12 / 52, "Monthly": 1,
                        "Quarterly": 3, "Annually": 12,
                    }.get(frequency, 1)
                elif _lease_period_for_date(expense.expense_date, frequency) == period:
                    expense_due += expense_amount_per_lease(expense, lease_count)
            due = rent_due + service_due + expense_due
            prior_fee_rows = fee_rows_by_lease_period[(lease.id, period)]
            schedule = configuration.get("rent_schedule", {}) if isinstance(configuration, dict) else {}
            grace_days = int(schedule.get("grace_period_days", lease.grace_period_days or 0))
            first_rent = configuration.get("first_month_rent", {}) if isinstance(configuration, dict) else {}
            if first_period and mid_month.get("normal_rent_starts", "next_period") == "next_period":
                due_date = (
                    lease.start_date + timedelta(days=int(first_rent.get("deadline_days", 0)))
                    if first_rent.get("due_timing") == "within_days" else lease.start_date
                )
            else:
                due_date = _period_due_date(period_start, frequency, configuration, lease)
            late_fee = 0.0
            if any(row.late_fee_waived for row in prior_fee_rows):
                late_fee = 0.0
            elif prior_fee_rows:
                late_fee = sum(_number(row.late_fee_amount) for row in prior_fee_rows)
            elif late_policy.get("enabled"):
                if as_of > due_date + timedelta(days=grace_days):
                    penalty = _number(late_policy.get("penalty_value"))
                    late_fee = penalty if late_policy.get("penalty_mode") == "fixed" else rent_due * penalty / 100
                    cap = _number(late_policy.get("maximum_amount"))
                    if cap > 0:
                        late_fee = min(late_fee, cap)
                    if paid_by_period[(lease.id, period)] >= due:
                        late_fee = 0.0
            paid = paid_by_period[(lease.id, period)]
            lease_outstanding += max(due + late_fee - paid, 0.0)
            penalty_trigger_date = due_date + timedelta(days=grace_days + 1)
            if late_fee > 0 and start <= penalty_trigger_date < end:
                property_penalties_expected[lease.property_id] += late_fee
                property_expected[lease.property_id] += late_fee
                month_label = penalty_trigger_date.strftime("%Y-%m")
                monthly[month_label]["late_penalties"] += late_fee
                monthly[month_label]["expected"] += late_fee
        credit = max(credits_by_lease[lease.id], 0.0)
        outstanding_by_property[lease.property_id] += max(lease_outstanding - credit, 0.0)

    unpaid_expected_by_property = defaultdict(float)
    for property_record in properties:
        unpaid_expected_by_property[property_record.id] = max(
            property_expected[property_record.id]
            - property_payments[property_record.id]
            - property_deposit_payments[property_record.id],
            0.0,
        )
    for month_start, _month_end in _month_windows(start, end):
        monthly.setdefault(month_start.strftime("%Y-%m"), {
            "expected": 0.0, "collected": 0.0, "expenses": 0.0,
            "rent": 0.0, "service_charge": 0.0, "allocated_expenses": 0.0,
            "deposits": 0.0, "late_penalties": 0.0, "deposits_collected": 0.0,
        })
    labels = sorted(monthly)
    unpaid_rent = sum(unpaid_expected_by_property.values())
    expected_rent = sum(property_expected.values())
    expected_operating_charges = expected_rent - sum(property_deposit_expected.values())
    rent_arrears = sum(outstanding_by_property.values())

    result = {
        "metrics": [
            {"label": "Tracked properties", "value": len(properties), "format": "count"},
            {"label": "Units", "value": unit_count, "format": "count"},
            {"label": "Recorded occupancy", "value": round(occupied / unit_count * 100, 1) if unit_count else None, "format": "percent"},
            {"label": "Expected rent (including allocated expenses)", "value": round(expected_rent, 2), "format": "amount", "description": "Obligations due in the selected period, including rent, service charges, tenant-allocated expenses, deposits and assessed late penalties. Deposits are refundable liabilities."},
            {"label": "Rent received in period", "value": round(collected, 2), "format": "amount"},
            {"label": "Unpaid expected rent", "value": round(unpaid_rent, 2), "format": "amount", "description": "Expected obligations not covered by rent and deposit receipts in the selected period; tenant surpluses are not netted against other tenants."},
            {"label": "Recorded expenses in period", "value": round(spent, 2), "format": "amount", "description": "Includes recorded property expenses and attributable employee payroll."},
            {"label": "Expected rent less recorded expenses", "value": round(expected_rent - spent, 2), "format": "amount", "description": "Gross obligations less recorded expenses; includes refundable deposits and is not a net-profit figure."},
            {"label": "Active tenants", "value": active_tenants, "format": "count"},
            {"label": "Open maintenance", "value": open_maintenance, "format": "count"},
        ],
        "trend": {
            "labels": [datetime.strptime(label, "%Y-%m").strftime("%b %Y") for label in labels],
            "expected": [round(monthly[label]["expected"], 2) for label in labels],
            "collected": [round(monthly[label]["collected"], 2) for label in labels],
            "deposits_collected": [round(monthly[label]["deposits_collected"], 2) for label in labels],
            "expenses": [round(monthly[label]["expenses"], 2) for label in labels],
        },
        "entities": [],
    }

    for prop in properties:
        prop_units = [unit for unit in units if unit.property_id == prop.id]
        prop_occupied = sum(1 for unit in prop_units if (unit.status or "").lower() == "occupied")
        result["entities"].append({
            "id": prop.id,
            "name": prop.name,
            "status": "Archived" if prop.archived_at else prop.status,
            "metrics": [
                {"label": "Units", "value": len(prop_units), "format": "count"},
                {"label": "Recorded occupancy", "value": round(prop_occupied / len(prop_units) * 100, 1) if prop_units else None, "format": "percent"},
                {"label": "Expected rent (including allocated expenses)", "value": round(property_expected[prop.id], 2), "format": "amount", "description": "Includes rent, service charges, allocated expenses and any deposits or late penalties due. Deposits are refundable liabilities."},
                {"label": "Rent received in period", "value": round(property_payments[prop.id], 2), "format": "amount"},
                {"label": "Unpaid expected rent", "value": round(unpaid_expected_by_property[prop.id], 2), "format": "amount"},
                {"label": "Recorded expenses in period", "value": round(property_expenses[prop.id] + payroll_expenses_by_property[prop.id], 2), "format": "amount", "description": "Includes recorded property expenses and attributable employee payroll."},
                {"label": "Expected rent less recorded expenses", "value": round(property_expected[prop.id] - property_expenses[prop.id] - payroll_expenses_by_property[prop.id], 2), "format": "amount", "description": "Gross obligations less expenses; includes refundable deposits and is not a net-profit figure."},
            ],
        })
    return result


def _construction_data(organization_id, start, end, site_id=None):
    sites_query = ConstructionSite.query.filter(
        ConstructionSite.organization_id == organization_id,
        ConstructionSite.archived_at.is_(None),
    )
    if site_id is not None:
        sites_query = sites_query.filter(ConstructionSite.id == site_id)
    sites = sites_query.order_by(ConstructionSite.name).all()
    if site_id is not None and not sites:
        return None

    site_ids = [site.id for site in sites]
    record_query = (
        ConstructionRecord.query.filter(
            ConstructionRecord.organization_id == organization_id,
            ConstructionRecord.site_id.in_(site_ids),
            ConstructionRecord.record_type.in_(
                ("expenses", "workers", *_CONSTRUCTION_ISSUE_TYPES)
            ),
        )
        if site_ids else None
    )
    all_records = record_query.all() if record_query is not None else []
    procurement_records = ConstructionProcurementRecord.query.filter(
        ConstructionProcurementRecord.organization_id == organization_id,
        ConstructionProcurementRecord.site_id.in_(site_ids),
    ).all() if site_ids else []

    period_totals = defaultdict(float)
    by_site = defaultdict(lambda: {"expenses": 0.0, "commitments": 0.0})
    lifetime_by_site = defaultdict(lambda: {"expenses": 0.0, "commitments": 0.0})
    workers_by_site = defaultdict(int)
    pending_procurement_by_site = defaultdict(int)
    open_issues_by_site = defaultdict(int)
    currencies = {site.id: (site.budget_currency or "Unspecified") for site in sites}
    for row in all_records:
        record_type = row.record_type
        status = (row.status or "").strip().lower()
        if record_type == "workers":
            workers_by_site[row.site_id] += 1
            continue
        if record_type == "material-requests":
            if status not in _CLOSED_PROCUREMENT_STATUSES:
                pending_procurement_by_site[row.site_id] += 1
            continue
        if record_type in _CONSTRUCTION_ISSUE_TYPES:
            if status not in _CLOSED_MAINTENANCE_STATUSES:
                open_issues_by_site[row.site_id] += 1
            continue

        amount = _record_amount(row.payload)
        lifetime_by_site[row.site_id]["expenses" if record_type == "expenses" else "commitments"] += amount
        if start <= _record_date(row) < end:
            key = (record_type, currencies[row.site_id])
            period_totals[key] += amount
            by_site[row.site_id]["expenses" if record_type == "expenses" else "commitments"] += amount

    # Procurement owns the operational order/request records. These values are
    # exposed for analytics now; Finance can later consume the persisted order
    # totals and currency without duplicating procurement transactions.
    completed_request_ids = {
        (row.payload or {}).get("request_id") for row in procurement_records
        if row.record_type == "order" and row.status == "completed"
    }
    for row in procurement_records:
        payload = row.payload or {}
        if row.record_type == "request" and row.status not in _CLOSED_PROCUREMENT_STATUSES and row.id not in completed_request_ids:
            pending_procurement_by_site[row.site_id] += 1
        if row.record_type != "order":
            continue
        total = _number(payload.get("total"))
        lifetime_by_site[row.site_id]["commitments"] += total
        if start <= _record_date(row) < end:
            period_totals[("purchase-orders", currencies[row.site_id])] += total
            by_site[row.site_id]["commitments"] += total

    total_budget_by_currency = defaultdict(float)
    total_spent_by_currency = defaultdict(float)
    for site in sites:
        total_budget_by_currency[currencies[site.id]] += _number(site.budget)
        total_spent_by_currency[currencies[site.id]] += lifetime_by_site[site.id]["expenses"]

    status_counts = defaultdict(int)
    for site in sites:
        status_counts[(site.status or "").strip().lower()] += 1
    today = date.today()
    metrics = [
        {"label": "Total Sites", "value": len(sites), "format": "count"},
        {"label": "Active Sites", "value": status_counts["active"], "format": "count"},
        {"label": "Planning Projects", "value": status_counts["planning"], "format": "count"},
        {"label": "Completed Projects", "value": status_counts["completed"], "format": "count"},
        {"label": "Suspended Projects", "value": status_counts["suspended"], "format": "count"},
        {"label": "Total Workers", "value": sum(workers_by_site.values()), "format": "count"},
        {"label": "Pending Procurement", "value": sum(pending_procurement_by_site.values()), "format": "count"},
        {"label": "Open Issues", "value": sum(open_issues_by_site.values()), "format": "count"},
        {"label": "Upcoming Deadlines", "value": sum(1 for site in sites if site.expected_completion and site.expected_completion >= today), "format": "count"},
        {"label": "Average progress", "value": round(sum(_number(site.progress) for site in sites) / len(sites), 1) if sites else None, "format": "percent"},
    ]
    for currency, amount in sorted(total_budget_by_currency.items()):
        metrics.append({"label": "Planned budget - " + currency, "value": round(amount, 2), "format": "amount", "currency": currency})
        if amount > 0:
            metrics.append({
                "label": "Budget utilization - " + currency,
                "value": round(total_spent_by_currency[currency] / amount * 100, 1),
                "format": "percent",
            })
    for (record_type, currency), amount in sorted(period_totals.items()):
        label = "Expenses in period" if record_type == "expenses" else "Orders recorded in period"
        metrics.append({"label": label + " - " + currency, "value": round(amount, 2), "format": "amount", "currency": currency})

    entities = []
    for site in sites:
        budget = _number(site.budget)
        lifetime = lifetime_by_site[site.id]
        entities.append({
            "id": site.id,
            "name": site.name,
            "status": "Archived" if site.archived_at else site.status,
            "metrics": [
                {"label": "Progress", "value": round(_number(site.progress), 1), "format": "percent"},
                {"label": "Budget", "value": round(budget, 2), "format": "amount", "currency": currencies[site.id]},
                {"label": "Spent", "value": round(lifetime["expenses"], 2), "format": "amount", "currency": currencies[site.id]},
                {"label": "Budget utilization", "value": round(lifetime["expenses"] / budget * 100, 1) if budget > 0 else None, "format": "percent"},
                {"label": "Workers", "value": workers_by_site[site.id], "format": "count"},
                {"label": "Pending procurement", "value": pending_procurement_by_site[site.id], "format": "count"},
                {"label": "Open issues", "value": open_issues_by_site[site.id], "format": "count"},
                {"label": "Upcoming deadline", "value": 1 if site.expected_completion and site.expected_completion >= today else 0, "format": "count"},
            ],
        })

    if site_id is not None:
        site = sites[0]
        budget = _number(site.budget)
        current = by_site[site.id]
        lifetime = lifetime_by_site[site.id]
        metrics = [
            {"label": "Progress", "value": round(_number(site.progress), 1), "format": "percent"},
            {"label": "Planned budget", "value": round(budget, 2), "format": "amount", "currency": currencies[site.id]},
            {"label": "Total recorded expenditure", "value": round(lifetime["expenses"], 2), "format": "amount", "currency": currencies[site.id]},
            {"label": "Recorded purchase order value", "value": round(lifetime["commitments"], 2), "format": "amount", "currency": currencies[site.id]},
            {"label": "Expenditure in period", "value": round(current["expenses"], 2), "format": "amount", "currency": currencies[site.id]},
            {"label": "Budget utilization", "value": round(lifetime["expenses"] / budget * 100, 1) if budget > 0 else None, "format": "percent"},
            {"label": "Workers", "value": workers_by_site[site.id], "format": "count"},
            {"label": "Pending procurement", "value": pending_procurement_by_site[site.id], "format": "count"},
            {"label": "Open issues", "value": open_issues_by_site[site.id], "format": "count"},
            {"label": "Upcoming deadline", "value": 1 if site.expected_completion and site.expected_completion >= today else 0, "format": "count"},
        ]
        entities = [{
            "id": site.id,
            "name": site.name,
            "status": "Archived" if site.archived_at else site.status,
            "metrics": metrics,
        }]
    return {"metrics": metrics, "entities": entities, "trend": None}


def _retail_data(organization_id, module_id, start, end, branch_id=None):
    branches_query = Branch.query.filter_by(
        organization_id=organization_id,
        module_id=module_id,
        is_active=True,
    )
    if branch_id is not None:
        branches_query = branches_query.filter(Branch.id == branch_id)
    branches = branches_query.order_by(Branch.name.asc(), Branch.id.asc()).all()
    if branch_id is not None and not branches:
        return None

    branch_ids = [branch.id for branch in branches]
    employees = defaultdict(int)
    products = defaultdict(int)
    stock_values = defaultdict(float)
    customers = defaultdict(int)
    period_sales = defaultdict(float)
    period_transactions = defaultdict(int)
    today_sales = defaultdict(float)
    today_transactions = defaultdict(int)

    if branch_ids:
        for row_branch_id, count in db.session.query(
            Employee.branch_id, func.count(Employee.id)
        ).filter(
            Employee.organization_id == organization_id,
            Employee.branch_id.in_(branch_ids),
        ).group_by(Employee.branch_id).all():
            employees[row_branch_id] = count

        for row_branch_id, count, stock_value in db.session.query(
            RetailProduct.branch_id,
            func.count(RetailProduct.id),
            func.coalesce(func.sum(RetailProduct.stock_quantity * RetailProduct.cost_price), 0),
        ).filter(
            RetailProduct.organization_id == organization_id,
            RetailProduct.branch_id.in_(branch_ids),
            RetailProduct.is_active.is_(True),
        ).group_by(RetailProduct.branch_id).all():
            products[row_branch_id] = count
            stock_values[row_branch_id] = float(stock_value or 0)

        for row_branch_id, count in db.session.query(
            RetailCustomerBranch.branch_id, func.count(RetailCustomerBranch.id)
        ).filter(
            RetailCustomerBranch.organization_id == organization_id,
            RetailCustomerBranch.branch_id.in_(branch_ids),
        ).group_by(RetailCustomerBranch.branch_id).all():
            customers[row_branch_id] = count

        start_at = datetime.combine(start, datetime.min.time())
        end_at = datetime.combine(end, datetime.min.time())
        today = date.today()
        today_start = datetime.combine(today, datetime.min.time())
        tomorrow_start = datetime.combine(today + timedelta(days=1), datetime.min.time())
        for row_branch_id, amount, count in db.session.query(
            RetailSale.branch_id,
            func.coalesce(func.sum(RetailSale.total_amount), 0),
            func.count(RetailSale.id),
        ).filter(
            RetailSale.organization_id == organization_id,
            RetailSale.branch_id.in_(branch_ids),
            RetailSale.timestamp >= start_at,
            RetailSale.timestamp < end_at,
        ).group_by(RetailSale.branch_id).all():
            period_sales[row_branch_id] = float(amount or 0)
            period_transactions[row_branch_id] = count
        for row_branch_id, amount, count in db.session.query(
            RetailSale.branch_id,
            func.coalesce(func.sum(RetailSale.total_amount), 0),
            func.count(RetailSale.id),
        ).filter(
            RetailSale.organization_id == organization_id,
            RetailSale.branch_id.in_(branch_ids),
            RetailSale.timestamp >= today_start,
            RetailSale.timestamp < tomorrow_start,
        ).group_by(RetailSale.branch_id).all():
            today_sales[row_branch_id] = float(amount or 0)
            today_transactions[row_branch_id] = count

    def unit_metrics(branch):
        return [
            {"label": "Employees", "value": employees[branch.id], "format": "count"},
            {"label": "Products", "value": products[branch.id], "format": "count"},
            {"label": "Stock Value", "value": round(stock_values[branch.id], 2), "format": "amount", "currency": "KSh"},
            {"label": "Today's Sales", "value": round(today_sales[branch.id], 2), "format": "amount", "currency": "KSh"},
            {"label": "Today's Transactions", "value": today_transactions[branch.id], "format": "count"},
            {"label": "Customers", "value": customers[branch.id], "format": "count"},
            {"label": "Sales in selected period", "value": round(period_sales[branch.id], 2), "format": "amount", "currency": "KSh"},
            {"label": "Transactions in selected period", "value": period_transactions[branch.id], "format": "count"},
        ]

    entities = [{
        "id": branch.id,
        "name": branch.name,
        "status": "Active" if branch.is_active else "Inactive",
        "metrics": unit_metrics(branch),
    } for branch in branches]
    return {
        "metrics": [
            {"label": "Retail Units", "value": len(branches), "format": "count"},
            {"label": "Employees", "value": sum(employees.values()), "format": "count"},
            {"label": "Products", "value": sum(products.values()), "format": "count"},
            {"label": "Stock Value", "value": round(sum(stock_values.values()), 2), "format": "amount", "currency": "KSh"},
            {"label": "Today's Sales", "value": round(sum(today_sales.values()), 2), "format": "amount", "currency": "KSh"},
            {"label": "Today's Transactions", "value": sum(today_transactions.values()), "format": "count"},
            {"label": "Customers", "value": sum(customers.values()), "format": "count"},
            {"label": "Sales in selected period", "value": round(sum(period_sales.values()), 2), "format": "amount", "currency": "KSh"},
            {"label": "Transactions in selected period", "value": sum(period_transactions.values()), "format": "count"},
        ],
        "entities": entities,
        "trend": None,
    }


def _module_analytics(organization_id, module, start, end, entity_id=None):
    if module["domain"] == "property":
        return _property_data(organization_id, start, end, entity_id)
    if module["domain"] == "construction":
        return _construction_data(organization_id, start, end, entity_id)
    if module["domain"] == "retail":
        return _retail_data(organization_id, module["id"], start, end, entity_id)
    return None


def _safe_module_analytics(organization_id, module, start, end, entity_id=None):
    """Keep one failing module provider from taking down organization analytics."""
    try:
        return _module_analytics(organization_id, module, start, end, entity_id)
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Analytics provider failed for organization_id=%s module_id=%s domain=%s",
            organization_id,
            module.get("id"),
            module.get("domain"),
        )
        return {
            "metrics": [],
            "entities": [],
            "trend": None,
            "analytics_error": "Analytics for this business domain could not be loaded. Other analytics remain available.",
        }


@analytics_bp.route("/dashboard/analytics")
def analytics_partial():
    context, error = _request_context()
    if error:
        return error
    user, organization = context
    if not user_can_view_analytics(user):
        return jsonify({"error": "You do not have permission to view analytics."}), 403
    return render_template(
        "analytics/analytics.html",
        organization=organization,
        overview_url="/api/analytics/organization",
        module_url_base="/api/analytics/modules",
    )


@analytics_bp.route("/api/analytics/organization")
def api_organization():
    context, error = _request_context()
    if error:
        return error
    user, organization = context
    if not user_can_view_analytics(user):
        return jsonify({"error": "You do not have permission to view analytics."}), 403
    window, error = _date_window()
    if error:
        return error
    range_key, start, end = window
    summaries = []
    for module in _analytics_modules_for_user(user, organization.id):
        analytics = _safe_module_analytics(organization.id, module, start, end)
        summaries.append({
            **module,
            "entity_count": len(analytics["entities"]) if analytics else 0,
            "summary": analytics["metrics"] if analytics else [],
            "analytics_error": analytics.get("analytics_error") if analytics else None,
        })
    return jsonify({
        "organization": {"id": organization.id, "name": organization.name},
        # Registration owns the organization's domain scope. Do not infer a
        # multi-domain workspace just because its module enrollments are
        # inconsistent; the client requires exactly one enabled module for a
        # single-domain workspace before opening its domain analytics.
        "management_scope": (
            organization.management_scope.value
            if is_initial_workspace_owner(user)
            else "single_domain"
        ),
        "range": range_key,
        "modules": summaries,
    })


@analytics_bp.route("/api/analytics/modules/<int:module_id>")
def api_module(module_id):
    context, error = _request_context()
    if error:
        return error
    user, organization = context
    if not user_can_view_analytics(user):
        return jsonify({"error": "You do not have permission to view analytics."}), 403
    window, error = _date_window()
    if error:
        return error
    range_key, start, end = window
    module = next(
        (item for item in _analytics_modules_for_user(user, organization.id) if item["id"] == module_id),
        None,
    )
    if module is None:
        return jsonify({"error": "Analytics module not found."}), 404
    if not has_workspace_permission(
        user, "analytics.view", module_id=module_id
    ):
        return jsonify({"error": "You do not have permission to view this module's analytics."}), 403
    analytics = _safe_module_analytics(organization.id, module, start, end)
    if analytics is None:
        return jsonify({
            "module": module, "range": range_key, "supported": False,
            "metrics": [], "entities": [], "trend": None,
        })
    return jsonify({"module": module, "range": range_key, "supported": True, **analytics})


@analytics_bp.route("/api/analytics/modules/<int:module_id>/entities/<int:entity_id>")
def api_entity(module_id, entity_id):
    context, error = _request_context()
    if error:
        return error
    user, organization = context
    if not user_can_view_analytics(user):
        return jsonify({"error": "You do not have permission to view analytics."}), 403
    window, error = _date_window()
    if error:
        return error
    range_key, start, end = window
    module = next(
        (item for item in _analytics_modules_for_user(user, organization.id) if item["id"] == module_id),
        None,
    )
    if module is None:
        return jsonify({"error": "Analytics module not found."}), 404
    resource_type = {
        "property": "property",
        "construction": "site",
        "retail": "branch",
    }.get(module["domain"], "")
    if not has_workspace_permission(
        user,
        "analytics.view",
        module_id=module_id,
        resource_type=resource_type,
        resource_id=entity_id,
    ):
        return jsonify({"error": "You do not have permission to view this analytics entity."}), 403
    analytics = _safe_module_analytics(organization.id, module, start, end, entity_id)
    if analytics is None:
        return jsonify({"error": "Analytics are not available for this module."}), 404
    if analytics.get("analytics_error"):
        return jsonify({"error": analytics["analytics_error"]}), 503
    entity_list = analytics.pop("entities", [])
    entity = entity_list[0] if entity_list else None
    if entity is None:
        return jsonify({"error": "Analytics entity not found."}), 404
    return jsonify({
        "module": module, "range": range_key, "supported": True,
        "entity": entity, **analytics,
    })
