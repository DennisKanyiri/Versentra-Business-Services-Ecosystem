"""Organization-wide module billing and plan enforcement."""

import calendar
import hashlib
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP

from flask import Blueprint, current_app, jsonify, redirect, render_template, request, session, url_for
from sqlalchemy.exc import SQLAlchemyError

from .. import db
from ..models.core.branches import Branch
from ..models.core.business_connections import BusinessConnection, ConnectionStatus
from ..models.core.employees import Employee
from ..models.core.modules import Module, ModuleStatus
from ..models.core.organization_modules import (
    ModuleConfigurationStatus,
    ModuleSubscriptionStatus,
    OrganizationModule,
)
from ..models.core.organizations import ManagementScope, Organization
from ..models.core.users import AccountStatus, User
from ..models.core.workspace_subscription import WorkspaceSubscription
from ..models.core.workspace_billing_support import WorkspaceBillingSupportRequest
from ..models.core.StkPushAttempt import StkPushAttempt
from ..services.workspace_billing_access import (
    module_access_is_current,
    module_access_map,
    module_access_until,
    workspace_access_is_current,
    workspace_access_until,
)
from ..services.integration_security import encryption_available
from ..services import stk_payments
from ..services.stk_payments import DuplicatePending, ProviderUnavailable
from ..services.mpesa_daraja import DarajaError
from ..security.workspace_permissions import is_initial_workspace_owner


billing_bp = Blueprint("billing", __name__, url_prefix="/billing")

ANNUAL_DISCOUNT_PERCENT = round((1 - 10 / 12) * 100, 2)
TRIAL_MONTHS = 1
TRIAL_TEST_DURATION_MINUTES = None  # Production uses the configured one-calendar-month trial.
TRIAL_FEATURE_LABEL = (
    f"{TRIAL_TEST_DURATION_MINUTES}-minute free trial"
    if TRIAL_TEST_DURATION_MINUTES is not None
    else "One-month free trial"
)
MODULE_MONTHLY_SURCHARGE = 300

# Suggested normalized model fields:
# Subscription: organization_id, management_scope, plan_key, plan_name,
# billing_interval, module_ids/names/count, base and module prices, monthly and
# yearly totals, amount_due_after_trial, currency, limits/features, trial and
# billing-period dates, paid_through, status, and payment status.
# SubscriptionPayment: subscription_id, amount, currency, provider, provider_ref,
# status, requested_at, confirmed_at, raw_callback.
# SubscriptionUsage: subscription_id, period_start, staff_users,
# linked_customers, messages_per_month, operating_units.
# SubscriptionAddon: subscription_id, addon_key, quantity, price, status.
BILLING_STATE_FIELDS = (
    "organization_id", "management_scope", "plan_key", "plan_name", "billing_interval",
    "module_ids", "module_names", "module_count", "monthly_base_price",
    "monthly_module_surcharge", "monthly_total", "yearly_total",
    "amount_due_after_trial", "currency", "limits", "features",
    "trial_started_at", "trial_ends_at", "current_period_starts_at",
    "paid_through", "status", "payment_status", "payment_confirmed_at",
    "pending_plan_change", "addons", "pending_addons", "usage", "history",
    "module_access", "outstanding_balances",
)

PLAN_DEFINITIONS = (
    {
        "key": "basic",
        "name": "Basic",
        "monthly_base_price": 700,
        "limits": {
            "staff_users": 3,
            "linked_customers": 50,
            "messages_per_month": 500,
            "operating_units": 15,
        },
        "features": [
            "Core business modules",
            "Customer mobile app linking",
            "Standard reports",
        ],
    },
    {
        "key": "pro",
        "name": "Pro",
        "monthly_base_price": 1200,
        "limits": {
            "staff_users": 10,
            "linked_customers": 500,
            "messages_per_month": 5000,
            "operating_units": 50,
        },
        "features": [
            "All Basic features",
            "Advanced reports and analytics",
            "Staff roles and permissions",
            "Priority support",
        ],
    },
    {
        "key": "max",
        "name": "Max",
        "monthly_base_price": 2000,
        "limits": {
            "staff_users": None,
            "linked_customers": None,
            "messages_per_month": None,
            "operating_units": None,
        },
        "features": [
            "All Pro features",
            "Advanced analytics",
            "Automation",
            "Custom roles and permissions",
            "Premium support",
        ],
    },
)

LIMIT_LABELS = {
    "staff_users": "Staff users",
    "linked_customers": "Linked customers",
    "messages_per_month": "Messages per month",
    "operating_units": "Operating units across all modules",
}

MODULE_ROUTE_PREFIXES = {
    "/real-estate": "Property Management",
    "/retail": "Retail & Commerce",
    "/construction": "Construction",
    "/dashboard/hospitality": "Hospitality",
}

OPERATING_UNIT_CREATE_ENDPOINTS = {
    "real_estate.api_create_property",
    "real_estate.api_restore_property",
    "construction.api_create_site",
    "retail.api_create_unit",
}
OPERATING_UNIT_ARCHIVE_ENDPOINTS = {
    "real_estate.api_archive_property",
    "construction.api_delete_site",
}

# The current module create APIs use sample in-memory records rather than
# Branch rows. Track their IDs separately and add them to persisted Branches.
OPERATING_UNITS_BY_ORGANIZATION = {}


def get_workspace_billing_state(organization_id):
    record = WorkspaceSubscription.query.filter_by(
        organization_id=organization_id
    ).first()
    if record is None:
        return None
    return record.configuration


def save_workspace_billing_state(organization_id, state, commit=True):
    record = WorkspaceSubscription.query.filter_by(
        organization_id=organization_id
    ).first()
    if record is None:
        record = WorkspaceSubscription(
            organization_id=organization_id,
            configuration=state,
        )
        db.session.add(record)
    else:
        record.configuration = state
    if commit:
        db.session.commit()
    else:
        db.session.flush()
    return state


def add_calendar_months(value, months):
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    day = min(value.day, calendar.monthrange(year, month)[1])
    return value.replace(year=year, month=month, day=day)


def parse_billing_datetime(value):
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str) and value.strip():
        try:
            result = datetime.fromisoformat(value.strip())
        except (TypeError, ValueError):
            return None
    else:
        return None
    if result.tzinfo is not None:
        result = result.astimezone(timezone.utc).replace(tzinfo=None)
    return result


def confirm_workspace_payment(organization_id, paid_through, now=None, module_ids=()):
    """Apply verified workspace and explicitly selected module entitlements.

    A successful workspace-plan payment does not grant module access by itself.
    Provider integrations must pass the module IDs included in the confirmed
    payment, so an STK Push callback cannot activate every enrolled module.
    """
    state = get_workspace_billing_state(organization_id)
    if not state:
        raise ValueError("The organization has no workspace plan to confirm.")

    paid_through = (
        parse_billing_datetime(paid_through)
        if isinstance(paid_through, str)
        else paid_through
    )
    if not isinstance(paid_through, datetime):
        raise TypeError("paid_through must be a datetime or ISO-8601 string.")
    if paid_through.tzinfo is not None:
        paid_through = paid_through.astimezone(timezone.utc).replace(tzinfo=None)

    now = now or datetime.utcnow()
    if now.tzinfo is not None:
        now = now.astimezone(timezone.utc).replace(tzinfo=None)
    configured_modules = configured_organization_modules(organization_id)
    configured_by_id = {module.id: (link, module) for link, module in configured_modules}
    try:
        selected_ids = {int(module_id) for module_id in (module_ids or ())}
    except (TypeError, ValueError):
        raise ValueError("module_ids must contain configured module IDs.")
    if any(module_id not in configured_by_id for module_id in selected_ids):
        raise ValueError("A paid module must be configured for this workspace.")
    if any(
        configured_by_id[module_id][1].status != ModuleStatus.ACTIVE
        or configured_by_id[module_id][0].status == ModuleSubscriptionStatus.SUSPENDED
        for module_id in selected_ids
    ):
        raise ValueError("A paid module must be active and available.")

    access = module_access_map(
        state,
        [module.id for _link, module in configured_modules],
    )
    pending = state.get("pending_plan_change")
    if pending:
        state.setdefault("history", []).append({
            "plan_key": state["plan_key"],
            "billing_interval": state["billing_interval"],
            "monthly_total": state["monthly_total"],
            "yearly_total": state["yearly_total"],
            "module_ids": list(state["module_ids"]),
            "confirmed_at": now.isoformat(),
        })
        for key in (
            "plan_key", "plan_name", "billing_interval", "management_scope",
            "module_ids", "module_names", "module_count", "monthly_base_price",
            "monthly_module_surcharge", "monthly_total", "yearly_total",
            "amount_due_after_trial", "currency", "limits", "features", "usage",
        ):
            state[key] = pending[key]
        state["pending_plan_change"] = None

    state.update({
        "status": "active",
        "payment_status": "confirmed",
        "payment_confirmed_at": now.isoformat(),
        "paid_through": paid_through.isoformat(),
        "current_period_starts_at": now.isoformat(),
    })
    for module_id in selected_ids:
        enrollment, _module = configured_by_id[module_id]
        access[str(module_id)] = paid_through.isoformat()
        if enrollment.status != ModuleSubscriptionStatus.SUSPENDED:
            enrollment.status = ModuleSubscriptionStatus.ACTIVE
        enrollment.expires_at = paid_through
    for enrollment, module in configured_modules:
        saved_until = parse_billing_datetime(access.get(str(module.id)))
        if saved_until and saved_until > paid_through:
            access[str(module.id)] = paid_through.isoformat()
            enrollment.expires_at = paid_through
    state["module_access"] = access
    interval = state.get("billing_interval", "monthly")
    multiplier = 10 if interval == "yearly" else 1
    balances = dict(state.get("outstanding_balances") or {})
    plan_rate = state.get("monthly_base_price")
    if plan_rate is not None:
        balances["workspace_plan"] = {
            "rate": str((Decimal(str(plan_rate)) * multiplier).quantize(Decimal("0.01"))),
            "interval": interval,
            "remaining": "0.00",
            "updated_at": now.isoformat(),
        }
    for module_id in selected_ids:
        balances["module:{}".format(module_id)] = {
            "rate": str(Decimal(str(MODULE_MONTHLY_SURCHARGE * multiplier)).quantize(Decimal("0.01"))),
            "interval": interval,
            "remaining": "0.00",
            "updated_at": now.isoformat(),
        }
    state["outstanding_balances"] = balances
    return save_workspace_billing_state(organization_id, state)


def get_operating_unit_count(organization_id):
    return Branch.query.filter_by(
        organization_id=organization_id,
        is_active=True,
    ).count() + len(OPERATING_UNITS_BY_ORGANIZATION.get(organization_id, set()))


def organization_modules(organization_id):
    now = datetime.utcnow()
    enabled = OrganizationModule.query.filter(
        OrganizationModule.organization_id == organization_id,
        OrganizationModule.status.in_(
            (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
        ),
        (OrganizationModule.expires_at.is_(None)) | (OrganizationModule.expires_at > now),
    ).all()
    modules_by_id = {
        module.id: module
        for module in Module.query.filter(Module.id.in_([link.module_id for link in enabled])).all()
    } if enabled else {}
    return [
        (link, modules_by_id[link.module_id])
        for link in enabled
        if link.module_id in modules_by_id
        and modules_by_id[link.module_id].status == ModuleStatus.ACTIVE
    ]


def configured_organization_modules(organization_id):
    """All retained enrollments, including suspended and expired modules."""
    rows = OrganizationModule.query.filter_by(
        organization_id=organization_id
    ).order_by(OrganizationModule.module_id).all()
    modules_by_id = {
        module.id: module
        for module in Module.query.filter(
            Module.id.in_([row.module_id for row in rows])
        ).all()
    } if rows else {}
    return [
        (row, modules_by_id[row.module_id])
        for row in rows
        if row.module_id in modules_by_id
    ]


def _billing_support_emails():
    configured = current_app.config.get("UOMS_SUPPORT_ADMIN_EMAILS")
    if isinstance(configured, str):
        values = configured.split(",")
    else:
        values = configured or []
    return {str(value).strip().casefold() for value in values if str(value).strip()}


def _is_billing_support_staff(user):
    return bool(user and user.email and user.email.casefold() in _billing_support_emails())


def _valid_payment_phone(value):
    phone = re.sub(r"[\s().-]", "", str(value or ""))
    if phone.startswith("00"):
        phone = "+" + phone[2:]
    digits = phone[1:] if phone.startswith("+") else phone
    if not digits.isdigit() or not 7 <= len(digits) <= 15:
        return None
    return phone


def _billing_period_seconds(interval):
    return 30 * 24 * 60 * 60 if interval == "monthly" else 365 * 24 * 60 * 60


def get_organization_usage(organization_id):
    return {
        "staff_users": Employee.query.filter_by(
            organization_id=organization_id,
            can_login=True,
            employment_status="Active",
        ).count(),
        "linked_customers": BusinessConnection.query.filter_by(
            organization_id=organization_id,
            status=ConnectionStatus.ACTIVE,
        ).filter(BusinessConnection.user_id.isnot(None)).count(),
        # Populate from the future message/outbox model; no such model exists yet.
        "messages_per_month": None,
        "operating_units": get_operating_unit_count(organization_id),
    }


def get_workspace_billing_context(user):
    organization = Organization.query.get(user.organization_id)
    state = get_workspace_billing_state(user.organization_id)
    usage = get_organization_usage(user.organization_id)
    configured_modules = configured_organization_modules(user.organization_id)
    expired = bool(state and not workspace_access_is_current(state))
    has_subscription = bool(state and not expired)
    deadline = workspace_access_until(state) if state else None
    remaining_seconds = (
        max(0, int((deadline - datetime.utcnow()).total_seconds()))
        if deadline else 0
    )
    return {
        "has_subscription": has_subscription,
        "subscription_status": (
            "payment_required"
            if expired
            else "trial" if state and state.get("payment_status") == "trial"
            else "active" if state else "not_selected"
        ),
        "expired": expired,
        "plan_name": state.get("plan_name") if state else None,
        "remaining_seconds": remaining_seconds,
        "remaining_ends_at": deadline.isoformat() if deadline else None,
        "management_scope": organization.management_scope.value if organization else "",
        "scope_label": (
            "Multi-business workspace"
            if organization and organization.management_scope == ManagementScope.MULTI_DOMAIN
            else "Single-business workspace"
        ),
        "modules": [module.name for _, module in configured_modules],
        "module_count": len(configured_modules),
        "active_module_count": len(organization_modules(user.organization_id)),
        "operating_unit_count": usage["operating_units"],
        "monthly_module_surcharge": MODULE_MONTHLY_SURCHARGE,
    }


def billing_module_rows(organization_id, state, interval="monthly", now=None):
    now = now or datetime.utcnow()
    configured = configured_organization_modules(organization_id)
    configured_ids = [module.id for _link, module in configured]
    access_map = module_access_map(state, configured_ids)
    base_current = workspace_access_is_current(state, now)
    rows = []
    for enrollment, module in configured:
        module_until = module_access_until(state, module.id, configured_ids)
        suspended = enrollment.status == ModuleSubscriptionStatus.SUSPENDED
        platform_available = module.status == ModuleStatus.ACTIVE
        enrollment_enabled = enrollment.status in (
            ModuleSubscriptionStatus.ACTIVE,
            ModuleSubscriptionStatus.TRIAL,
        )
        module_paid = bool(module_until and module_until > now)
        rows.append({
            "id": module.id,
            "name": module.name,
            "description": module.description or "",
            "status": enrollment.status.value,
            "configuration_status": enrollment.configuration_status.value,
            "suspended": suspended,
            "platform_available": platform_available,
            "enabled": enrollment_enabled,
            "paid_through": module_until.isoformat() if module_until else None,
            "paid": module_paid,
            "accessible": bool(
                base_current and module_paid and enrollment_enabled
                and not suspended and platform_available
                and (enrollment.expires_at is None or enrollment.expires_at > now)
            ),
            "selectable": platform_available and not suspended,
            "monthly_charge": MODULE_MONTHLY_SURCHARGE,
            "yearly_charge": MODULE_MONTHLY_SURCHARGE * 10,
            "monthly_outstanding": str(Decimal(MODULE_MONTHLY_SURCHARGE).quantize(Decimal("0.01"))),
            "yearly_outstanding": str(Decimal(MODULE_MONTHLY_SURCHARGE * 10).quantize(Decimal("0.01"))),
            "outstanding_amount": str(Decimal(MODULE_MONTHLY_SURCHARGE * (10 if interval == "yearly" else 1)).quantize(Decimal("0.01"))),
            "balance_open": False,
            "legacy_entitlement": str(module.id) in access_map,
        })
    return rows


def build_plan_catalog(module_count=0):
    plans = []
    limits_by_plan = {}
    # The workspace plan is independent of its configured module count.
    # Module access is quoted separately for the uncovered workspace term.
    surcharge = MODULE_MONTHLY_SURCHARGE

    for definition in PLAN_DEFINITIONS:
        monthly_base = definition["monthly_base_price"]
        monthly_total = monthly_base
        yearly_total = monthly_total * 10
        limits = [
            {
                "key": key,
                "label": LIMIT_LABELS[key],
                "value": value,
            }
            for key, value in definition["limits"].items()
        ]
        plans.append({
            "key": definition["key"],
            "name": definition["name"],
            "tagline": "Workspace services with a fixed monthly or yearly rate.",
            "monthly_base_price": monthly_base,
            "module_monthly_surcharge": surcharge,
            "module_count": module_count,
            "monthly_total": monthly_total,
            "yearly_total": yearly_total,
            "prices": {
                "monthly": {
                    "per_month": monthly_total,
                    "total": monthly_total,
                    "savings_percent": 0,
                },
                "yearly": {
                    "per_month": round(yearly_total / 12, 2),
                    "total": yearly_total,
                    "savings_percent": ANNUAL_DISCOUNT_PERCENT,
                },
            },
            "limits": limits,
            "features": [TRIAL_FEATURE_LABEL, *definition["features"]],
            "includes_previous": False,
        })
        limits_by_plan[definition["key"]] = dict(definition["limits"])

    return plans, limits_by_plan


def sync_workspace_module_billing_state(organization_id):
    """Keep the saved subscription snapshot aligned with the live module set."""
    state = get_workspace_billing_state(organization_id)
    if not state:
        return False

    configured_modules = configured_organization_modules(organization_id)
    configured_ids = [module.id for _link, module in configured_modules]
    access = module_access_map(state, configured_ids)
    # Normalize legacy/runtime values before writing them back to the JSON
    # subscription snapshot. Some callers may have already parsed these into
    # datetime objects, while persisted snapshots normally contain ISO strings.
    for module_id, value in list(access.items()):
        parsed_until = parse_billing_datetime(value)
        if parsed_until:
            access[module_id] = parsed_until.isoformat()
        else:
            access.pop(module_id, None)
    if state.get("payment_status") == "trial":
        trial_until = parse_billing_datetime(state.get("trial_ends_at"))
        if trial_until:
            for module_id in configured_ids:
                access[str(module_id)] = trial_until.isoformat()
    workspace_until = workspace_access_until(state)
    if workspace_until:
        for link, module in configured_modules:
            raw_until = parse_billing_datetime(access.get(str(module.id)))
            if raw_until and raw_until > workspace_until:
                access[str(module.id)] = workspace_until.isoformat()
                link.expires_at = workspace_until
    state["module_access"] = access
    plan = next(
        (item for item in PLAN_DEFINITIONS if item["key"] == state.get("plan_key")),
        None,
    )
    if not plan:
        return False

    organization = Organization.query.filter_by(id=organization_id).first()
    module_ids = configured_ids
    module_names = [module.name for _, module in configured_modules]

    def update_snapshot(snapshot):
        interval = snapshot.get("billing_interval")
        if interval not in {"monthly", "yearly"}:
            return False
        previous_base = snapshot.get("monthly_base_price")
        if (
            isinstance(previous_base, bool)
            or not isinstance(previous_base, (int, float))
        ):
            previous_base = plan["monthly_base_price"]
        monthly_total = previous_base
        yearly_total = previous_base * 10
        limits = dict(snapshot.get("limits") or {})
        limits.pop("modules", None)
        snapshot.update({
            "management_scope": (
                organization.management_scope.value
                if organization else snapshot.get("management_scope")
            ),
            "module_ids": module_ids,
            "module_names": module_names,
            "module_count": len(module_ids),
            "monthly_base_price": previous_base,
            "monthly_module_surcharge": MODULE_MONTHLY_SURCHARGE,
            "monthly_total": monthly_total,
            "yearly_total": yearly_total,
            "amount_due_after_trial": (
                monthly_total if interval == "monthly" else yearly_total
            ),
            "limits": limits,
            "usage": get_organization_usage(organization_id),
        })
        return True

    update_snapshot(state)
    pending = state.get("pending_plan_change")
    if isinstance(pending, dict):
        update_snapshot(pending)
    save_workspace_billing_state(organization_id, state, commit=False)
    return True


def expire_billing_state(state, now=None):
    if not state:
        return True

    now = now or datetime.utcnow()
    access_until = workspace_access_until(state)
    if access_until and access_until > now:
        return False

    state["status"] = "payment_required"
    state["payment_status"] = "payment_required"
    state.setdefault("access_blocked_at", now.isoformat())
    return True


def get_current_user():
    email = session.get("email")
    return User.query.filter_by(email=email).first() if email else None


def build_billing_modal(user, target_module_name=None, manage_plan=False):
    organization = Organization.query.get(user.organization_id)
    if not organization:
        return None, (jsonify({"status": "error", "message": "The organization is unavailable."}), 404)

    configured_modules = configured_organization_modules(organization.id)
    module_names = [module.name for _, module in configured_modules]
    if target_module_name and target_module_name not in module_names:
        return None, (jsonify({"status": "error", "message": "This module is not enabled for your organization."}), 403)

    state = get_workspace_billing_state(organization.id)
    if state:
        manage_plan = True
    expired = expire_billing_state(state)
    usage = get_organization_usage(organization.id)
    plans, limits_by_plan = build_plan_catalog(len(configured_modules))

    current_subscription = None
    current_plan = None
    if state:
        current_plan = next(
            (plan for plan in plans if plan["key"] == state.get("plan_key")),
            None,
        )
        current_subscription = {
            "plan": state["plan_key"],
            "billing_interval": state["billing_interval"],
            "module_count": len(module_names),
            "monthly_total": (
                current_plan["monthly_total"]
                if current_plan else state["monthly_total"]
            ),
            "management_scope": organization.management_scope.value,
            "status": (
                "payment_required" if expired
                else "trial" if state.get("payment_status") == "trial"
                else "active"
            ),
            "trial_ends_at": state["trial_ends_at"],
        }
    pricing_changed = bool(state and not current_plan)

    modal = {
        "state": "available",
        "catalog_mode": "fixed_tiers",
        "is_plan_change": bool(state and manage_plan),
        "module": {
            "key": target_module_name or "organization",
            "display_name": organization.name,
        },
        "organization": {
            "id": organization.id,
            "name": organization.name,
            "management_scope": organization.management_scope.value,
            "scope_label": (
                "Multi-business workspace"
                if organization.management_scope == ManagementScope.MULTI_DOMAIN
                else "Single-business workspace"
            ),
            "modules": module_names,
            "module_count": len(module_names),
            "module_monthly_surcharge": MODULE_MONTHLY_SURCHARGE,
            "operating_unit_count": usage["operating_units"],
            "subscription_status": state["status"] if state else "not_selected",
            "expired": expired if state else False,
        },
        "target_module_name": target_module_name,
        "currency": {"code": "KES", "symbol": "KSh"},
        "billing": {
            "default": state["billing_interval"] if state and not expired else "monthly",
            "intervals": [
                {"key": "monthly", "label": "Monthly", "discount_percent": 0},
                {"key": "yearly", "label": "Yearly", "discount_percent": ANNUAL_DISCOUNT_PERCENT},
            ],
        },
        "metrics": [],
        "usage": usage,
        "plans": plans,
        "plan_order": [plan["key"] for plan in plans],
        "limits_by_plan": limits_by_plan,
        "notices": {
            "enforcement": (
                "The workspace plan has a fixed monthly or yearly rate independent of module count. "
                "Optional module access is charged separately and only for the uncovered portion "
                "of the workspace access period. Operating-unit limits are shared across modules. Access is blocked after "
                f"the {TRIAL_FEATURE_LABEL.lower()} until payment is confirmed. Message totals include "
                "system notifications and business-to-customer communications."
            ),
            "confirm": (
                "Plan selection does not collect money. Complete payment using the M-PESA prompt in "
                "Workspace Billing to apply a plan change and add access time."
            ),
        },
        "current_subscription": current_subscription,
        "pricing_changed": pricing_changed,
    }
    return modal, None


def deny_subscription():
    return jsonify({
        "status": "error",
        "code": "organization_subscription_required",
        "message": "This workspace is unavailable until its plan payment is confirmed.",
        "redirect_url": "/dashboard",
    }), 402


@billing_bp.before_app_request
def enforce_workspace_billing():
    if (
        "/static/" in request.path
        or request.endpoint == "static"
        or (request.endpoint and request.endpoint.endswith(".static"))
    ):
        return None

    user = get_current_user()
    if user and (
        user.account_status != AccountStatus.ACTIVE
        or user.organization_id is None
    ):
        session.clear()
        return jsonify({
            "status": "error",
            "message": "An active organization account is required.",
        }), 403
    if not user:
        return None

    endpoint = request.endpoint or ""
    owner = is_initial_workspace_owner(user)
    state = get_workspace_billing_state(user.organization_id)
    expired = bool(state and expire_billing_state(state))
    has_plan = state is not None
    owner_setup_endpoints = {
        "dashboard.dashboard",
        "dashboard.dashboard_settings",
        "dashboard.settings_api",
        "dashboard.settings_password",
        "dashboard.settings_two_factor_setup",
        "dashboard.settings_two_factor_enable",
        "dashboard.settings_two_factor_disable",
        "dashboard.settings_notifications",
    }
    is_logout = endpoint in {"home.logout", "logout"} or request.path.rstrip("/") == "/logout"

    if is_logout:
        return None
    if not has_plan or expired:
        if endpoint == "billing.workspace_billing_page" and not owner:
            return jsonify({
                "status": "error",
                "message": "Only the workspace owner can restore access while billing is locked.",
            }), 403
        if (
            endpoint.startswith("billing.")
            or endpoint == "dashboard.dashboard"
            or (owner and endpoint == "home.home")
            or (owner and not has_plan and endpoint in owner_setup_endpoints)
            or (endpoint == "billing.support_queue" and _is_billing_support_staff(user))
        ):
            return None
        is_fragment = request.headers.get("X-Requested-With") == "XMLHttpRequest"
        is_api = (
            request.path.startswith("/api/")
            or request.accept_mimetypes.accept_json
        )
        if (
            request.method == "GET"
            and not is_fragment
            and not is_api
            and request.accept_mimetypes.best == "text/html"
        ):
            return redirect(url_for("dashboard.dashboard"))
        return deny_subscription()

    module_name = next(
        (name for prefix, name in MODULE_ROUTE_PREFIXES.items()
         if request.path == prefix or request.path.startswith(prefix + "/")),
        None,
    )
    if not module_name:
        return None
    module = Module.query.filter_by(name=module_name).first()
    if not module:
        return None
    if module.status != ModuleStatus.ACTIVE:
        return jsonify({"status": "error", "message": "This module is not available in the current release."}), 403
    module_link = OrganizationModule.query.filter(
        OrganizationModule.organization_id == user.organization_id,
        OrganizationModule.module_id == module.id,
        OrganizationModule.status.in_(
            (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
        ),
        (OrganizationModule.expires_at.is_(None))
        | (OrganizationModule.expires_at > datetime.utcnow()),
    ).first()
    if not module_link:
        return jsonify({"status": "error", "message": "This module is not enabled for your organization."}), 403

    if not module_access_is_current(
        state,
        module.id,
        configured_module_ids=[item.id for _row, item in configured_organization_modules(user.organization_id)],
    ):
        return jsonify({
            "status": "error",
            "code": "module_payment_required",
            "message": "This module needs its own confirmed billing coverage before it can be opened.",
            "module_id": module.id,
            "module_name": module.name,
        }), 402

    if request.method == "POST" and request.endpoint in OPERATING_UNIT_CREATE_ENDPOINTS:
        limits = state.get("limits", {})
        maximum_units = limits.get("operating_units")
        current_units = get_operating_unit_count(user.organization_id)
        if maximum_units is not None and current_units >= maximum_units:
            return jsonify({
                "status": "error",
                "code": "operating_unit_limit_reached",
                "message": (
                    "This plan allows up to {} operating units across all enabled modules. "
                    "Request an upgrade to add another unit."
                ).format(maximum_units),
                "data": {"current": current_units, "limit": maximum_units},
            }), 403
    return None


@billing_bp.after_app_request
def track_sample_operating_units(response):
    if response.status_code < 200 or response.status_code >= 300:
        return response

    endpoint = request.endpoint
    if endpoint not in OPERATING_UNIT_CREATE_ENDPOINTS | OPERATING_UNIT_ARCHIVE_ENDPOINTS:
        return response

    user = get_current_user()
    if not user:
        return response

    tracked_units = OPERATING_UNITS_BY_ORGANIZATION.setdefault(user.organization_id, set())
    if endpoint in OPERATING_UNIT_CREATE_ENDPOINTS:
        unit_id = (request.view_args or {}).get("property_id")
        if not unit_id:
            data = response.get_json(silent=True) or {}
            unit = data.get("data", data) if isinstance(data, dict) else {}
            unit_id = unit.get("id") if isinstance(unit, dict) else None
        tracked_units.add(unit_id or "{}:{}".format(endpoint, uuid.uuid4().hex))
    else:
        view_args = request.view_args or {}
        unit_id = view_args.get("property_id") or view_args.get("site_id") or view_args.get("unit_id")
        if unit_id:
            tracked_units.discard(unit_id)
    return response


@billing_bp.route("/modal", methods=["POST"])
def billing_modal():
    user = get_current_user()
    if not user:
        return jsonify({"status": "error", "message": "Please sign in to manage workspace billing."}), 401
    if user.account_status != AccountStatus.ACTIVE or user.organization_id is None:
        return jsonify({"status": "error", "message": "An active organization account is required."}), 403
    if not is_initial_workspace_owner(user):
        return jsonify({"status": "error", "message": "Only the workspace owner can manage billing."}), 403

    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"status": "error", "message": "Use the workspace billing interface."}), 400
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "Submit valid billing options."}), 400
    target_module_name = (data.get("moduleName") or "").strip() or None
    manage_plan = data.get("managePlan") is True or data.get("organizationPlan") is True
    modal, error_response = build_billing_modal(user, target_module_name, manage_plan)
    if error_response:
        return error_response
    return render_template("dashboard/partials/configuration_modal.html", modal=modal)


@billing_bp.route("/select-plan", methods=["POST"])
def select_organization_plan():
    user = get_current_user()
    if not user:
        return jsonify({"status": "error", "message": "Please sign in to select a plan."}), 401
    if user.account_status != AccountStatus.ACTIVE or user.organization_id is None:
        return jsonify({"status": "error", "message": "An active organization account is required."}), 403
    if not is_initial_workspace_owner(user):
        return jsonify({"status": "error", "message": "Only the workspace owner can manage billing."}), 403

    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"status": "error", "message": "Use the workspace billing interface."}), 400
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "Submit valid billing options."}), 400
    plan_key = data.get("plan")
    billing_interval = data.get("billingInterval")
    if not isinstance(plan_key, str) or not isinstance(billing_interval, str):
        return jsonify({"status": "error", "message": "Choose a valid plan and billing period."}), 400
    if data.get("requirements") not in ({}, None):
        return jsonify({"status": "error", "message": "Plan requirements are not accepted."}), 400
    if billing_interval not in ("monthly", "yearly"):
        return jsonify({"status": "error", "message": "Choose monthly or yearly billing."}), 400

    definition = next((item for item in PLAN_DEFINITIONS if item["key"] == plan_key), None)
    if not definition:
        return jsonify({"status": "error", "message": "The selected plan is invalid."}), 400

    organization = Organization.query.get(user.organization_id)
    if not organization:
        return jsonify({"status": "error", "message": "The organization is unavailable."}), 404

    configured_modules = configured_organization_modules(organization.id)
    target_module_name = (data.get("targetModuleName") or "").strip() or None
    module_names = [module.name for _, module in configured_modules]
    if target_module_name and target_module_name not in module_names:
        return jsonify({"status": "error", "message": "This module is not enabled for your organization."}), 403

    usage = get_organization_usage(organization.id)
    plans, _ = build_plan_catalog(len(configured_modules))
    plan = next(item for item in plans if item["key"] == plan_key)
    now = datetime.utcnow()
    existing = get_workspace_billing_state(organization.id)
    first_access = existing is None
    amount_due_after_trial = plan["prices"][billing_interval]["total"]
    selected_data = {
        "plan_key": plan["key"],
        "plan_name": plan["name"],
        "billing_interval": billing_interval,
        "management_scope": organization.management_scope.value,
        "module_ids": [module.id for _, module in configured_modules],
        "module_names": module_names,
        "module_count": len(module_names),
        "monthly_base_price": plan["monthly_base_price"],
        "monthly_module_surcharge": plan["module_monthly_surcharge"],
        "monthly_total": plan["monthly_total"],
        "yearly_total": plan["yearly_total"],
        "amount_due_after_trial": amount_due_after_trial,
        "currency": "KES",
        "limits": {
            limit["key"]: limit["value"]
            for limit in plan["limits"]
        },
        "features": [
            feature for feature in plan["features"]
            if feature != TRIAL_FEATURE_LABEL
        ],
        "usage": usage,
    }

    if first_access:
        trial_ends_at = (
            now + timedelta(minutes=TRIAL_TEST_DURATION_MINUTES)
            if TRIAL_TEST_DURATION_MINUTES is not None
            else add_calendar_months(now, TRIAL_MONTHS)
        )
        state = {
            **selected_data,
            "organization_id": organization.id,
            "status": "trial",
            "payment_status": "trial",
            "trial_started_at": now.isoformat(),
            "trial_ends_at": trial_ends_at.isoformat(),
            "current_period_starts_at": trial_ends_at.isoformat(),
            "paid_through": None,
            "payment_confirmed_at": None,
            "pending_plan_change": None,
            "addons": [],
            "pending_addons": [],
            "history": [],
            "payments": [],
            "outstanding_balances": {},
            "module_access": {
                str(module.id): trial_ends_at.isoformat()
                for _link, module in configured_modules
            },
        }
        save_workspace_billing_state(organization.id, state, commit=False)
        for module_link, module in configured_modules:
            if module_link.status != ModuleSubscriptionStatus.SUSPENDED:
                module_link.status = ModuleSubscriptionStatus.TRIAL
            module_link.expires_at = trial_ends_at
            module_link.configuration_status = ModuleConfigurationStatus.CONFIGURED
        db.session.commit()
        message = (
            f"Your organization's {TRIAL_FEATURE_LABEL.lower()} has started "
            "for all enabled modules."
        )
    else:
        # Payment integration hook: request a quote/payment for this complete
        # workspace snapshot. On verified payment, move it to history/current
        # subscription and update payment_status/paid_through; never trust a
        # browser-supplied confirmation.
        existing["pending_plan_change"] = {
            **selected_data,
            "requested_at": now.isoformat(),
            "payment_status": "pending",
            "apply_after_payment": True,
        }
        state = save_workspace_billing_state(organization.id, existing)
        message = (
            "The workspace-wide plan change is pending. Complete payment from Workspace "
            "Billing to apply the selected plan and extend access."
        )

    state = get_workspace_billing_state(organization.id)
    open_module = None
    if first_access and organization.management_scope == ManagementScope.SINGLE_DOMAIN:
        open_module = target_module_name or (module_names[0] if module_names else None)
    return jsonify({
        "status": "success",
        "message": message,
        "data": {
            "organization_id": organization.id,
            "organization_name": organization.name,
            "management_scope": organization.management_scope.value,
            "module_names": module_names,
            "module_count": len(module_names),
            "module_monthly_surcharge": plan["module_monthly_surcharge"],
            "first_access": first_access,
            "open_module": open_module,
            "module_name": open_module,
            "module_code": open_module,
            "plan_key": plan["key"],
            "billing_interval": billing_interval,
            "monthly_total": plan["monthly_total"],
            "yearly_total": plan["yearly_total"],
            "amount_due_after_trial": amount_due_after_trial,
            "trial_ends_at": state["trial_ends_at"],
            "status": state["status"],
        },
    })


@billing_bp.get("/workspace")
def workspace_billing_page():
    user = get_current_user()
    if not user or user.organization_id is None:
        return jsonify({"status": "error", "message": "Sign in to view workspace billing."}), 401
    organization = Organization.query.filter_by(id=user.organization_id).first()
    if not organization:
        return jsonify({"status": "error", "message": "The workspace is unavailable."}), 404

    state = get_workspace_billing_state(organization.id)
    locked = not state or not workspace_access_is_current(state)
    if locked and not is_initial_workspace_owner(user):
        return jsonify({
            "status": "error",
            "message": "Only the workspace owner can restore access while billing is locked.",
        }), 403
    configured_modules = configured_organization_modules(organization.id)
    plans, _limits = build_plan_catalog(len(configured_modules))
    selected_state = (
        state.get("pending_plan_change") or state
        if state else None
    )
    selected_plan = None
    interval = "monthly"
    if selected_state:
        interval = selected_state.get("billing_interval", "monthly")
        if interval not in {"monthly", "yearly"}:
            interval = "monthly"
        selected_plan = next(
            (plan for plan in plans if plan["key"] == selected_state.get("plan_key")),
            None,
        )

    billing_plan_charges = {"monthly": "0.00", "yearly": "0.00"}
    if selected_plan:
        billing_plan_charges = {
            "monthly": str(Decimal(str(selected_plan["monthly_base_price"])).quantize(Decimal("0.01"))),
            "yearly": str(Decimal(str(selected_plan["monthly_base_price"] * 10)).quantize(Decimal("0.01"))),
        }

    expired = bool(state and not workspace_access_is_current(state))
    deadline_value = None
    if state:
        deadline = workspace_access_until(state)
        deadline_value = deadline.isoformat() if deadline else None
    deadline = parse_billing_datetime(deadline_value) if deadline_value else None
    remaining_seconds = (
        max(0, int((deadline - datetime.utcnow()).total_seconds()))
        if deadline else 0
    )
    return render_template(
        "dashboard/partials/workspace_billing.html",
        billing_organization_name=organization.name,
        billing_state=state,
        billing_status=(
            "payment_required"
            if expired
            else "trial" if state and state.get("payment_status") == "trial"
            else "active" if state else "not_selected"
        ),
        billing_expired=expired,
        billing_deadline=deadline.isoformat() if deadline else "",
        billing_remaining_seconds=remaining_seconds,
        billing_modules=[module.name for _enrollment, module in configured_modules],
        billing_modules_data=billing_module_rows(organization.id, state, interval),
        billing_plan=selected_plan,
        billing_interval=interval,
        billing_plans=plans,
        billing_plan_charges=billing_plan_charges,
        billing_plan_balance_open=False,
        billing_base_charge_required=bool(
            state and (
                expired
                or state.get("pending_plan_change")
            )
        ),
        billing_default_amount="",
        billing_owner_phone=user.phone or "",
        billing_can_manage=is_initial_workspace_owner(user),
        billing_is_support_staff=_is_billing_support_staff(user),
        billing_payments=list(reversed((state or {}).get("payments", []))),
        billing_history=list(reversed((state or {}).get("history", []))),
        billing_notifications=list(reversed((state or {}).get("owner_notifications", []))),
    )


def _workspace_checkout_quote(organization, state, include_plan, module_ids, interval, now=None):
    now = now or datetime.utcnow()
    if interval not in {"monthly", "yearly"}:
        return None, ("Choose monthly or yearly billing.", 400)
    configured = configured_organization_modules(organization.id)
    by_id = {module.id: (enrollment, module) for enrollment, module in configured}
    if len(set(module_ids)) != len(module_ids):
        return None, ("A module can only be selected once.", 400)
    selected = []
    for module_id in module_ids:
        pair = by_id.get(module_id)
        if not pair:
            return None, ("A selected module is not enrolled in this workspace.", 409)
        enrollment, module = pair
        if module.status != ModuleStatus.ACTIVE:
            return None, ("A selected module is unavailable in this release.", 409)
        if enrollment.status == ModuleSubscriptionStatus.SUSPENDED:
            return None, ("Restore a suspended module before paying for its access.", 409)
        selected.append(pair)

    pending = state.get("pending_plan_change") or None
    workspace_until = workspace_access_until(state)
    base_due = not workspace_access_is_current(state, now) or pending is not None
    if base_due and not include_plan:
        return None, ("Include the workspace plan to restore or continue workspace access.", 409)
    workspace_interval = state.get("billing_interval")
    if not include_plan and interval != workspace_interval:
        return None, (
            "Module billing must use the workspace's current {} period.".format(
                workspace_interval if workspace_interval in {"monthly", "yearly"} else "billing"
            ),
            409,
        )
    if not include_plan and not selected:
        return None, ("Select the workspace plan or at least one module to pay for.", 400)
    definition = next((row for row in PLAN_DEFINITIONS if row["key"] == (pending or state).get("plan_key")), None)
    if not definition:
        return None, ("Select a valid workspace plan before payment.", 409)

    multiplier = 10 if interval == "yearly" else 1
    period_seconds = _billing_period_seconds(interval)
    plan_start = plan_end = None
    plan_amount = Decimal("0.00")
    if include_plan:
        plan_start = max(now, workspace_until) if workspace_until and workspace_until > now else now
        plan_end = plan_start + timedelta(seconds=period_seconds)
        target_end = plan_end
        plan_amount = Decimal(str(definition["monthly_base_price"] * multiplier)).quantize(Decimal("0.01"))
    else:
        if not workspace_until or workspace_until <= now:
            return None, ("Workspace access has ended. Include the workspace plan to continue.", 409)
        target_end = workspace_until

    configured_ids = [module.id for _enrollment, module in configured]
    module_quotes = []
    for enrollment, module in selected:
        previous_until = module_access_until(state, module.id, configured_ids)
        starts_at = max(now, previous_until) if previous_until and previous_until > now else now
        seconds = max(0, int((target_end - starts_at).total_seconds()))
        rate = Decimal(str(MODULE_MONTHLY_SURCHARGE * multiplier))
        amount = (rate * Decimal(seconds) / Decimal(period_seconds)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if seconds and amount <= 0:
            amount = Decimal("0.01")
        module_quotes.append({
            "module_id": module.id, "module_name": module.name,
            "amount": amount, "rate": rate, "starts_at": starts_at,
            "paid_through": target_end, "credited_seconds": seconds,
            "enrollment": enrollment,
        })
    total = plan_amount + sum((row["amount"] for row in module_quotes), Decimal("0.00"))
    if total <= 0:
        return None, ("The selected modules are already covered through the workspace access date.", 409)
    return {
        "interval": interval, "period_seconds": period_seconds,
        "include_plan": include_plan, "plan": definition,
        "plan_start": plan_start, "plan_end": plan_end,
        "plan_amount": plan_amount, "target_end": target_end,
        "module_quotes": module_quotes, "total": total.quantize(Decimal("0.01")),
    }, None


@billing_bp.get("/quote")
def quote_workspace_payment():
    user = get_current_user()
    if not user:
        return jsonify({"status": "error", "message": "Please sign in to view billing."}), 401
    if not is_initial_workspace_owner(user):
        return jsonify({"status": "error", "message": "Only the workspace owner can review a payment."}), 403
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"status": "error", "message": "Use the secure billing checkout."}), 400
    organization = Organization.query.filter_by(id=user.organization_id).first()
    state = get_workspace_billing_state(user.organization_id)
    if not organization or not state:
        return jsonify({"status": "error", "message": "Choose a workspace plan before payment."}), 409
    interval = request.args.get("interval", "monthly")
    include_value = request.args.get("include_plan", "false")
    raw_ids = request.args.getlist("module_ids")
    if include_value not in {"true", "false"} or len(raw_ids) > 100 or any(not item.isdigit() for item in raw_ids):
        return jsonify({"status": "error", "message": "The checkout selection is invalid."}), 400
    quote, error = _workspace_checkout_quote(organization, state, include_value == "true", [int(item) for item in raw_ids], interval)
    if error:
        return jsonify({"status": "error", "message": error[0]}), error[1]
    return jsonify({"status": "success", "data": {
        "amount": str(quote["total"]), "interval": interval, "currency": "KES",
        "workspace_paid_through": quote["target_end"].isoformat(),
        "plan_amount": str(quote["plan_amount"]),
        "module_amount": str(sum((row["amount"] for row in quote["module_quotes"]), Decimal("0.00"))),
        "modules": [{"id": row["module_id"], "name": row["module_name"], "amount": str(row["amount"])} for row in quote["module_quotes"]],
    }})


def post_confirmed_workspace_billing_payment(attempt, *, receipt, amount, paid_at):
    """Apply a verified Daraja payment to the existing workspace billing state."""
    from .project_wiring import LedgerRejected

    organization = db.session.get(Organization, attempt.organization_id)
    owner = db.session.get(User, attempt.workspace_owner_id)
    if (
        organization is None
        or owner is None
        or owner.organization_id != organization.id
        or owner.account_status != AccountStatus.ACTIVE
        or not is_initial_workspace_owner(owner)
    ):
        raise LedgerRejected("The payment no longer belongs to an active workspace owner.")
    state = get_workspace_billing_state(organization.id)
    selection = attempt.checkout_selection
    if not state or not isinstance(selection, dict):
        raise LedgerRejected("The saved workspace checkout is unavailable.")
    include_plan = selection.get("include_plan")
    interval = selection.get("billing_interval")
    module_ids = selection.get("module_ids")
    phone = selection.get("phone")
    if (
        type(include_plan) is not bool
        or interval not in {"monthly", "yearly"}
        or not isinstance(module_ids, list)
        or any(type(module_id) is not int or module_id <= 0 for module_id in module_ids)
        or not isinstance(phone, str)
    ):
        raise LedgerRejected("The saved workspace checkout details are invalid.")
    duplicate = next(
        (row for row in state.get("payments", []) if row.get("request_id") == attempt.request_id),
        None,
    )
    if duplicate:
        if duplicate.get("reference") == receipt and duplicate.get("request_fingerprint") == attempt.request_fingerprint:
            return receipt
        raise LedgerRejected("This workspace checkout has already been paid with another receipt.")

    quote, quote_error = _workspace_checkout_quote(
        organization, state, include_plan, module_ids, interval, now=attempt.created_at
    )
    if quote_error:
        raise LedgerRejected(quote_error[0])
    confirmed = Decimal(str(amount)).quantize(Decimal("0.01"))
    expected = Decimal(str(attempt.amount)).quantize(Decimal("0.01"))
    if confirmed != expected or quote["total"] != expected:
        raise LedgerRejected("The confirmed payment does not match the saved workspace quote.")

    now = paid_at or datetime.utcnow()
    selected_ids = [row["module_id"] for row in quote["module_quotes"]]
    module_grants = [{
        "module_id": row["module_id"], "module_name": row["module_name"],
        "starts_at": row["starts_at"].isoformat(),
        "paid_through": quote["target_end"].isoformat(),
        "credited_seconds": row["credited_seconds"],
        "amount_applied": str(row["amount"]), "remaining_balance": "0.00",
    } for row in quote["module_quotes"]]
    workspace_grant = None
    if include_plan:
        confirm_workspace_payment(
            organization.id,
            quote["plan_end"],
            now=now,
            module_ids=selected_ids,
        )
        state = get_workspace_billing_state(organization.id)
        state["current_period_starts_at"] = quote["plan_start"].isoformat()
        state["paid_through"] = quote["plan_end"].isoformat()
        workspace_grant = {
            "starts_at": quote["plan_start"].isoformat(),
            "paid_through": quote["plan_end"].isoformat(),
            "credited_seconds": quote["period_seconds"],
            "amount_applied": str(quote["plan_amount"]),
            "remaining_balance": "0.00",
        }
    else:
        access = module_access_map(state, [module.id for _link, module in configured_organization_modules(organization.id)])
        balances = dict(state.get("outstanding_balances") or {})
        for row in quote["module_quotes"]:
            enrollment = row["enrollment"]
            enrollment.expires_at = quote["target_end"]
            if enrollment.status != ModuleSubscriptionStatus.SUSPENDED:
                enrollment.status = ModuleSubscriptionStatus.ACTIVE
            access[str(row["module_id"])] = quote["target_end"].isoformat()
            balances[f"module:{row['module_id']}"] = {
                "rate": str(row["rate"]), "interval": interval,
                "remaining": "0.00", "updated_at": now.isoformat(),
            }
        state["module_access"] = access
        state["outstanding_balances"] = balances

    if include_plan:
        balances = dict(state.get("outstanding_balances") or {})
        for row in quote["module_quotes"]:
            balances[f"module:{row['module_id']}"] = {
                "rate": str(row["rate"]), "interval": interval,
                "remaining": "0.00", "updated_at": now.isoformat(),
            }
        state["outstanding_balances"] = balances

    module_amount = sum((row["amount"] for row in quote["module_quotes"]), Decimal("0.00"))
    summary = (["Workspace: {}".format(format_billing_time(quote["period_seconds"]))] if workspace_grant else [])
    summary.extend(f"{row['module_name']} through workspace access end" for row in module_grants)
    grant_starts = [datetime.fromisoformat(row["starts_at"]) for row in module_grants]
    if workspace_grant:
        grant_starts.append(quote["plan_start"])
    payment = {
        "reference": receipt, "request_id": attempt.request_id,
        "request_fingerprint": attempt.request_fingerprint,
        "amount": str(expected), "quoted_amount": str(expected),
        "remaining_balance": "0.00", "overpayment": "0.00", "currency": "KES",
        "method": "M-PESA STK Push", "phone": phone, "status": "confirmed",
        "plan_key": quote["plan"]["key"], "plan_name": quote["plan"]["name"],
        "billing_interval": interval, "include_plan": include_plan,
        "plan_charge": str(quote["plan_amount"]), "module_charge": str(module_amount),
        "plan_paid_amount": str(quote["plan_amount"]), "module_paid_amount": str(module_amount),
        "module_ids": selected_ids, "module_names": [row["module_name"] for row in module_grants],
        "module_grants": module_grants, "workspace_grant": workspace_grant,
        "access_summary": "; ".join(summary),
        "credited_seconds": max([quote["period_seconds"] if workspace_grant else 0] + [row["credited_seconds"] for row in module_grants]),
        "credit_starts_at": min(grant_starts).isoformat() if grant_starts else now.isoformat(),
        "credit_ends_at": quote["target_end"].isoformat(), "confirmed_at": now.isoformat(),
    }
    state.setdefault("payments", []).append(payment)
    notification = {
        "id": uuid.uuid4().hex,
        "message": f"M-PESA payment of KSh {expected} confirmed for {organization.name}.",
        "created_at": now.isoformat(), "payment_reference": receipt,
    }
    state.setdefault("owner_notifications", []).append(notification)
    save_workspace_billing_state(organization.id, state, commit=False)
    return receipt


def _workspace_daraja_credentials():
    credentials = {
        "environment": current_app.config.get("DARAJA_ENV", "sandbox"),
        "transaction_type": current_app.config.get("DARAJA_TRANSACTION_TYPE", "paybill"),
        "shortcode": current_app.config.get("DARAJA_SHORTCODE", ""),
        "consumer_key": current_app.config.get("DARAJA_CONSUMER_KEY", ""),
        "consumer_secret": current_app.config.get("DARAJA_CONSUMER_SECRET", ""),
        "passkey": current_app.config.get("DARAJA_PASSKEY", ""),
    }
    if (
        credentials["environment"] not in {"sandbox", "production"}
        or credentials["transaction_type"] not in {"paybill", "till"}
        or not credentials["shortcode"].isdigit()
        or not 5 <= len(credentials["shortcode"]) <= 10
        or any(not credentials[key] for key in ("consumer_key", "consumer_secret", "passkey"))
        or not encryption_available()
        or not current_app.config.get("PUBLIC_BASE_URL")
        or len(current_app.config.get("DARAJA_CALLBACK_TOKEN", "")) < 32
    ):
        return None
    return credentials


@billing_bp.post("/pay")
def request_workspace_payment():
    """Start a real Daraja prompt; workspace access changes only after confirmation."""
    user = get_current_user()
    if not user:
        return jsonify({"status": "error", "message": "Please sign in to make a payment."}), 401
    if not is_initial_workspace_owner(user):
        return jsonify({"status": "error", "message": "Only the workspace owner can make a payment."}), 403
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"status": "error", "message": "Use the secure billing checkout."}), 400
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"status": "error", "message": "Submit the checkout details as JSON."}), 400
    if "amount" in payload:
        return jsonify({"status": "error", "message": "Payment amounts are calculated from the selected plan and period. Refresh checkout."}), 400
    allowed_fields = {"request_id", "phone", "include_plan", "billing_interval", "module_ids"}
    if set(payload) - allowed_fields:
        return jsonify({"status": "error", "message": "Checkout contains unsupported fields. Refresh and review the fixed quote."}), 400
    request_id = str(payload.get("request_id") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{12,80}", request_id):
        return jsonify({"status": "error", "message": "Refresh checkout and try the payment again."}), 400
    phone = _valid_payment_phone(payload.get("phone"))
    if phone is None:
        return jsonify({"status": "error", "message": "Enter a valid payment phone number."}), 400
    include_plan = payload.get("include_plan")
    interval = payload.get("billing_interval")
    module_ids = payload.get("module_ids")
    if type(include_plan) is not bool or interval not in {"monthly", "yearly"}:
        return jsonify({"status": "error", "message": "Choose a valid plan period and payment selection."}), 400
    if not isinstance(module_ids, list) or len(module_ids) > 100 or any(type(value) is not int or value <= 0 for value in module_ids):
        return jsonify({"status": "error", "message": "The selected module list is invalid."}), 400
    organization = Organization.query.filter_by(id=user.organization_id).first()
    state = get_workspace_billing_state(user.organization_id)
    if not organization or not state:
        return jsonify({"status": "error", "message": "Choose a workspace plan before making a payment."}), 409

    fingerprint = hashlib.sha256(
        "{}|{}|{}|{}".format(
            include_plan, interval, ",".join(str(value) for value in sorted(module_ids)), phone
        ).encode("utf-8")
    ).hexdigest()
    duplicate = next((row for row in state.get("payments", []) if row.get("request_id") == request_id), None)
    if duplicate:
        if duplicate.get("request_fingerprint") and duplicate["request_fingerprint"] != fingerprint:
            return jsonify({"status": "error", "message": "This checkout request was already used for different details. Refresh and review the payment."}), 409
        return jsonify({"status": "success", "message": "This payment was already applied.", "data": {
            "payment": duplicate, "paid_through": state.get("paid_through"), "already_applied": True,
        }}), 200

    quote, quote_error = _workspace_checkout_quote(organization, state, include_plan, module_ids, interval)
    if quote_error:
        return jsonify({"status": "error", "message": quote_error[0]}), quote_error[1]
    if quote["total"] != quote["total"].to_integral_value():
        return jsonify({"status": "error", "message": "M-PESA accepts whole-shilling amounts. Adjust the selected billing items and review the updated quote."}), 409

    pending = StkPushAttempt.query.filter_by(
        attempt_kind="workspace_billing", organization_id=organization.id,
        workspace_owner_id=user.id, request_id=request_id,
    ).filter(StkPushAttempt.status.notin_(("posted", "failed", "cancelled", "rejected_mismatch"))).first()
    if pending:
        if pending.request_fingerprint != fingerprint:
            return jsonify({"status": "error", "message": "This checkout request was already used for different details. Refresh and review the payment."}), 409
        return jsonify({"status": "success", "data": {
            "attempt_id": str(pending.id), "status": pending.status,
            "message": pending.result_desc or "Check your phone to complete the M-PESA prompt.",
        }}), 202

    credentials = _workspace_daraja_credentials()
    if credentials is None:
        return jsonify({"status": "error", "message": "Workspace M-PESA checkout is not configured yet. Contact the workspace administrator."}), 503
    selection = {
        "include_plan": include_plan,
        "billing_interval": interval,
        "module_ids": sorted(set(module_ids)),
        "phone": phone,
    }
    try:
        attempt_id, result = stk_payments.start_attempt(
            relationship_id=0,
            customer_id=user.id,
            customer_type="workspace_user",
            property_id=None,
            lease_id=None,
            period=interval,
            amount=quote["total"],
            phone=phone,
            account_reference=f"WS{organization.id}",
            credentials=credentials,
            attempt_kind="workspace_billing",
            organization_id=organization.id,
            workspace_owner_id=user.id,
            request_id=request_id,
            request_fingerprint=fingerprint,
            checkout_selection=selection,
        )
    except DuplicatePending:
        return jsonify({"status": "error", "message": "An M-PESA prompt is already pending. Check your phone or wait before trying again."}), 409
    except ProviderUnavailable:
        current_app.logger.exception("Unable to start workspace M-PESA checkout for organization %s.", organization.id)
        return jsonify({"status": "error", "message": "The M-PESA prompt could not be started. Try again shortly."}), 503
    return jsonify({
        "status": "success",
        "message": result["customer_message"],
        "data": {"attempt_id": str(attempt_id), "status": "pending"},
    }), 202


@billing_bp.get("/stk-attempt/<int:attempt_id>")
def workspace_stk_attempt_status(attempt_id):
    user = get_current_user()
    if not user:
        return jsonify({"status": "error", "message": "Please sign in to view this payment."}), 401
    if not is_initial_workspace_owner(user):
        return jsonify({"status": "error", "message": "Only the workspace owner can view this payment."}), 403
    attempt = StkPushAttempt.query.filter_by(
        id=attempt_id, attempt_kind="workspace_billing",
        organization_id=user.organization_id, workspace_owner_id=user.id,
    ).first()
    if attempt is None:
        return jsonify({"status": "error", "message": "Payment request not found."}), 404
    state = get_workspace_billing_state(user.organization_id) or {}
    payment = next((row for row in state.get("payments", []) if row.get("request_id") == attempt.request_id), None)
    status_message = {
        "posted": "Payment confirmed and workspace access updated.",
        "paid_unposted": "M-PESA confirmed the payment. Workspace access is being reconciled; contact support if it does not update.",
        "failed": "The M-PESA request was not completed. You can try again.",
        "cancelled": "The M-PESA request was cancelled.",
        "rejected_mismatch": "The payment needs manual verification. Contact support before retrying.",
        "request_unknown": "The M-PESA request could not be confirmed. Check with support before retrying.",
    }.get(attempt.status, "Check your phone to complete the M-PESA prompt.")
    return jsonify({"status": "success", "data": {
        "attempt_id": str(attempt.id), "attempt_status": attempt.status,
        "message": status_message,
        "payment": ({"amount": payment.get("amount"), "reference": payment.get("reference")} if payment else None),
        "paid_through": state.get("paid_through") if payment else None,
    }})

def format_billing_time(seconds):
    seconds = max(0, int(seconds or 0))
    days = seconds // 86400
    hours = (seconds % 86400) // 3600
    return "{}d {}h".format(days, hours)


@billing_bp.post("/support/request")
def submit_billing_support_request():
    user = get_current_user()
    if not user or user.account_status != AccountStatus.ACTIVE or not user.organization_id:
        return jsonify({"status": "error", "message": "Sign in to contact billing support."}), 401
    payload = request.get_json(silent=True)
    message = str((payload or {}).get("message", "")).strip() if isinstance(payload, dict) else ""
    if len(message) < 10 or len(message) > 3000:
        return jsonify({"status": "error", "message": "Describe the billing issue in 10 to 3,000 characters."}), 400
    organization = Organization.query.filter_by(id=user.organization_id).first()
    if organization is None:
        return jsonify({"status": "error", "message": "The workspace could not be found."}), 404

    support_request = WorkspaceBillingSupportRequest(
        organization_id=organization.id,
        opened_by_user_id=user.id,
        opened_by_name=user.name,
        opened_by_email=user.email,
        message=message,
    )
    try:
        db.session.add(support_request)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Workspace billing support request could not be saved.")
        return jsonify({"status": "error", "message": "Support could not save this request. Please try again."}), 500
    return jsonify({
        "status": "success",
        "message": "Your support request was saved. Support staff can now review it.",
        "data": {"id": support_request.id, "created_at": support_request.created_at.isoformat()},
    }), 201


@billing_bp.get("/support")
def support_queue():
    user = get_current_user()
    if not _is_billing_support_staff(user):
        return jsonify({"status": "error", "message": "Billing support access is not authorized."}), 403
    requests_list = WorkspaceBillingSupportRequest.query.order_by(
        WorkspaceBillingSupportRequest.created_at.desc(),
        WorkspaceBillingSupportRequest.id.desc(),
    ).limit(200).all()
    return render_template(
        "dashboard/partials/workspace_billing_support.html",
        support_requests=requests_list,
    )


@billing_bp.post("/support/<int:request_id>/resolve")
def resolve_billing_support_request(request_id):
    user = get_current_user()
    if not _is_billing_support_staff(user):
        return jsonify({"status": "error", "message": "Billing support access is not authorized."}), 403
    support_request = WorkspaceBillingSupportRequest.query.filter_by(id=request_id).first()
    if support_request is None:
        return jsonify({"status": "error", "message": "The support request could not be found."}), 404
    support_request.status = "resolved"
    support_request.resolved_at = datetime.utcnow()
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Billing support request could not be resolved.")
        return jsonify({"status": "error", "message": "Unable to update this support request."}), 500
    return jsonify({"status": "success", "message": "Support request marked resolved."})
