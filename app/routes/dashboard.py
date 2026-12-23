from datetime import datetime
from pathlib import Path
import shutil
import uuid
from urllib.parse import quote

from flask import Blueprint, current_app, g, render_template, session, redirect, url_for, request, jsonify, send_from_directory
from werkzeug.security import check_password_hash, generate_password_hash
from ..models.core.users import User
from ..models.core.organizations import BUSINESS_TYPES, Organization, ManagementScope
from ..models.core.organization_modules import OrganizationModule
from ..models.core.modules import Module, ModuleStatus
from ..models.core.calendar_event import CalendarEvent
from ..models.core.branches import Branch
from ..models.core.employees import Employee
from ..models.core.finance_transaction import FinanceTransaction
from ..models.core.saved_report import SavedReport
from .. import db
from .billing import get_workspace_billing_context, get_workspace_billing_state
from ..services.workspace_billing_access import (
    module_access_is_current,
    workspace_access_is_current,
)
from ..models.core.organization_modules import ModuleSubscriptionStatus
from ..models.core.users import AccountStatus
from ..models.core.roles import RoleStatus
from ..models.core.user_preferences import UserPreference, WorkspaceNotification
from ..models.mobile import (
    MobileUserConversation,
    MobileUserMessage,
    MobileBusinessJoinRequest,
    MobileCustomerNotification,
    MobileUserBusinessJoinRequest,
    MobileUserNotification,
)
from ..models.core.business_connections import BusinessConnection, ConnectionStatus
from ..models.modules.property.availability_requests import PropertyAvailabilityRequest
from ..models.modules.property.leases import PropertyLease
from ..models.modules.property.properties import Property
from ..models.modules.property.tenants import Tenant as PropertyTenant
from ..models.modules.property.units import PropertyUnit
from ..models.modules.construction.projects import ConstructionSite
from ..security.workspace_permissions import (
    accessible_resource_ids,
    has_workspace_permission,
    is_initial_workspace_owner,
    single_account_module_id,
    workspace_permission_codes,
    workspace_permission_codes_for_module,
)
from ..services.customer_messaging import staff_can_access_customer_conversation
from ..services.property_connections import (
    active_tenant_for_identity,
    active_lease_for_tenant,
)
from sqlalchemy.orm import joinedload
from sqlalchemy import or_
from ..security.totp import matching_totp_counter, totp_secret
from sqlalchemy.exc import SQLAlchemyError, IntegrityError


dashboard_bp = Blueprint("dashboard", __name__, static_folder="../static/dashboard", template_folder="../templates/dashboard")


def _dashboard_home_data(organization_id):
    transactions = FinanceTransaction.query.filter_by(
        organization_id=organization_id,
    ).options(
        joinedload(FinanceTransaction.module),
        joinedload(FinanceTransaction.created_by),
    ).order_by(
        FinanceTransaction.created_at.desc(),
        FinanceTransaction.id.desc(),
    ).limit(10).all()
    reports = SavedReport.query.filter_by(
        organization_id=organization_id,
    ).options(
        joinedload(SavedReport.module),
        joinedload(SavedReport.created_by),
    ).order_by(
        SavedReport.created_at.desc(),
        SavedReport.id.desc(),
    ).limit(10).all()
    calendar_events = CalendarEvent.query.filter_by(
        organization_id=organization_id,
    ).options(
        joinedload(CalendarEvent.module),
        joinedload(CalendarEvent.created_by),
    ).order_by(
        CalendarEvent.created_at.desc(),
        CalendarEvent.id.desc(),
    ).limit(10).all()
    workspace_notifications = WorkspaceNotification.query.filter_by(
        organization_id=organization_id,
    ).order_by(
        WorkspaceNotification.created_at.desc(),
        WorkspaceNotification.id.desc(),
    ).limit(10).all()

    actor_ids = {
        notification.actor_user_id
        for notification in workspace_notifications
        if notification.actor_user_id is not None
    }
    notification_actors = {}
    if actor_ids:
        notification_actors = dict(
            User.query.with_entities(User.id, User.name).filter(
                User.id.in_(actor_ids),
                User.organization_id == organization_id,
            ).all()
        )

    activities = []
    for transaction in transactions:
        activities.append({
            "title": "{} transaction".format(transaction.transaction_type.title()),
            "description": transaction.description,
            "module": transaction.module.name if transaction.module else "Finance",
            "activity_type": "finance",
            "icon": "💳",
            "created_by": transaction.created_by.name if transaction.created_by else "System",
            "created_at": transaction.created_at,
        })
    for report in reports:
        activities.append({
            "title": report.title,
            "description": "{} report for {}.".format(
                report.report_type.replace("_", " ").title(),
                report.scope_label,
            ),
            "module": report.module.name if report.module else "Reports",
            "activity_type": "report",
            "icon": "📊",
            "created_by": report.created_by.name if report.created_by else "System",
            "created_at": report.created_at,
        })
    for event in calendar_events:
        activities.append({
            "title": event.title,
            "description": event.description,
            "module": event.module.name if event.module else "Calendar",
            "activity_type": "calendar",
            "icon": "📅",
            "created_by": event.created_by.name if event.created_by else "System",
            "created_at": event.created_at,
        })
    for notification in workspace_notifications:
        activities.append({
            "title": notification.event_type.replace(".", " ").title(),
            "description": notification.message,
            "module": "Workspace",
            "activity_type": "notification",
            "icon": "🔔",
            "created_by": notification_actors.get(notification.actor_user_id, "System"),
            "created_at": notification.created_at,
        })
    activities.sort(key=lambda activity: activity["created_at"], reverse=True)

    return {
        "home_metrics": {
            "pending_approvals": FinanceTransaction.query.filter_by(
                organization_id=organization_id,
            ).filter(
                db.func.lower(FinanceTransaction.status) == "pending",
            ).count(),
            "recent_transactions": FinanceTransaction.query.filter_by(
                organization_id=organization_id,
            ).count(),
            "reports_generated": SavedReport.query.filter_by(
                organization_id=organization_id,
            ).count(),
            "system_alerts": WorkspaceNotification.query.filter_by(
                organization_id=organization_id,
            ).count(),
        },
        "workspace_notifications": workspace_notifications[:5],
        "recent_activities": activities[:10],
    }


def _empty_dashboard_home_data():
    return {
        "home_metrics": {
            "pending_approvals": None,
            "recent_transactions": None,
            "reports_generated": None,
            "system_alerts": None,
        },
        "workspace_notifications": [],
        "recent_activities": [],
    }


def get_dashboard_modules(organization_id, user=None):
    modules = []
    billing_state = get_workspace_billing_state(organization_id)
    configured_module_ids = [row[0] for row in db.session.query(
        OrganizationModule.module_id
    ).filter_by(organization_id=organization_id).all()]
    permission_codes = (
        set(workspace_permission_codes(user)) if user is not None else None
    )
    organization_modules = OrganizationModule.query.filter_by(
        organization_id=organization_id
    ).all()
    for organization_module in organization_modules:
        if organization_module.status not in (
            ModuleSubscriptionStatus.ACTIVE,
            ModuleSubscriptionStatus.TRIAL,
        ):
            continue
        if (
            organization_module.expires_at is not None
            and organization_module.expires_at <= datetime.utcnow()
        ):
            continue
        module = Module.query.filter_by(id=organization_module.module_id).first()
        if module and module.status == ModuleStatus.ACTIVE and module_access_is_current(
            billing_state,
            module.id,
            configured_module_ids=configured_module_ids,
        ) and (
            user is None
            or any(
                permission.code in permission_codes
                for permission in module.permissions
            )
        ):
            modules.append({
                "id": module.id,
                "name": module.name,
                "status": organization_module.configuration_status.value,
            })
    return sorted(modules, key=lambda item: item["id"])


def _account_dashboard_modules(user, modules):
    if is_initial_workspace_owner(user):
        return modules
    module_id = single_account_module_id(
        user,
        [module["id"] for module in modules],
    )
    return [module for module in modules if module["id"] == module_id]


def _dashboard_view_for_user(user, organization, modules=None, preference=None):
    organization_view = getattr(
        organization.management_scope,
        "value",
        organization.management_scope,
    )
    if not is_initial_workspace_owner(user):
        return ManagementScope.SINGLE_DOMAIN.value

    if preference is None:
        preference = UserPreference.query.filter_by(user_id=user.id).first()
    if preference is None:
        return organization_view

    if preference.dashboard_view == ManagementScope.MULTI_DOMAIN.value:
        return ManagementScope.MULTI_DOMAIN.value
    if preference.dashboard_view == ManagementScope.SINGLE_DOMAIN.value:
        if modules is None:
            modules = get_dashboard_modules(user.organization_id, user)
        allowed_module_ids = {module["id"] for module in modules}
        if preference.dashboard_module_id in allowed_module_ids:
            return ManagementScope.SINGLE_DOMAIN.value
    return organization_view


@dashboard_bp.before_request
def enforce_dashboard_access():
    if request.endpoint == "dashboard.static":
        return None
    email = session.get("email")
    if not email:
        if request.path.startswith("/api/"):
            return jsonify({"status": "error", "message": "Authentication is required."}), 401
        return redirect(url_for("home.home"))
    user = User.query.filter_by(email=email).first()
    if (
        user is None
        or user.organization_id is None
        or user.account_status != AccountStatus.ACTIVE
    ):
        session.clear()
        if request.path.startswith("/api/"):
            return jsonify({"status": "error", "message": "An active organization account is required."}), 403
        return redirect(url_for("home.home"))
    g.dashboard_user = user

    billing_state = get_workspace_billing_state(user.organization_id)
    billing_lockout_view = not workspace_access_is_current(billing_state)

    required_permission = {
        "dashboard.dashboard": "dashboard.view",
        "dashboard.dashboard_home_content": "dashboard.view",
        "dashboard.dashboard_users": "admin.manage_users",
        "dashboard.dashboard_settings": "dashboard.view",
        "dashboard.settings_api": "dashboard.view",
        "dashboard.delete_organization": "dashboard.view",
        "dashboard.settings_password": "dashboard.view",
        "dashboard.settings_two_factor_setup": "dashboard.view",
        "dashboard.settings_two_factor_enable": "dashboard.view",
        "dashboard.settings_two_factor_disable": "dashboard.view",
        "dashboard.settings_notifications": "admin.manage_permissions",
        "dashboard.dashboard_finance": "finance.view",
        "dashboard.profile": "dashboard.view",
        "dashboard.profile_update": "dashboard.view",
        "dashboard.profile_password": "dashboard.view",
        "dashboard.dashboard_location": "dashboard.view",
        "dashboard.create_partial": "dashboard.view",
        "dashboard.modules_overview": "dashboard.view",
    }.get(request.endpoint)
    if (
        required_permission
        and not (billing_lockout_view and request.endpoint == "dashboard.dashboard")
        and not has_workspace_permission(user, required_permission)
    ):
        if request.path.startswith("/api/"):
            return jsonify({"status": "error", "message": "You do not have permission to access this page."}), 403
        return "You do not have permission to access this page.", 403


def _customer_message_permission(user, permission):
    """Permission codes include grants scoped to an individual property."""
    return permission in set(workspace_permission_codes(user))


def _customer_message_isoformat(value):
    return value.isoformat() if value else None


def _customer_message_conversation(user, conversation_id, permission):
    conversation = MobileUserConversation.query.filter_by(
        id=conversation_id,
        organization_id=user.organization_id,
    ).first()
    if conversation is None:
        return None, None
    allowed, context = staff_can_access_customer_conversation(
        user, conversation, permission
    )
    return (conversation, context) if allowed else (None, None)


def _customer_message_read_cursors(user):
    preference = UserPreference.query.filter_by(user_id=user.id).first()
    settings = preference.notification_preferences if preference else {}
    cursors = settings.get("customer_message_reads", {}) if isinstance(settings, dict) else {}
    return cursors if isinstance(cursors, dict) else {}


def _customer_message_is_unread(conversation, latest_message, read_cursors):
    if latest_message is None or latest_message.sender_mobile_user_id is None:
        return False
    try:
        last_seen_id = int(read_cursors.get(str(conversation.id), 0) or 0)
    except (TypeError, ValueError):
        last_seen_id = 0
    return latest_message.id > last_seen_id


@dashboard_bp.get("/api/messages/inbox")
def customer_messages_inbox_api():
    user = g.dashboard_user
    if not _customer_message_permission(user, "messages.view"):
        return jsonify({"status": "error", "message": "You do not have permission to view customer messages."}), 403
    try:
        limit = int(request.args.get("limit", "50"))
        offset = int(request.args.get("offset", "0"))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Message limit and offset must be numeric."}), 400
    if not 1 <= limit <= 100 or not 0 <= offset <= 100000:
        return jsonify({"status": "error", "message": "Message pagination is outside the permitted range."}), 400

    property_module = Module.query.filter_by(name="Property Management").first()
    if property_module is None:
        return jsonify({"items": [], "unread_count": 0, "limit": limit, "offset": offset, "has_more": False})
    organization_wide = (
        has_workspace_permission(user, "messages.view")
        or has_workspace_permission(
            user, "messages.view", module_id=property_module.id
        )
    )
    property_ids = None if organization_wide else accessible_resource_ids(
        user, "messages.view", property_module.id, "property"
    )
    if property_ids == set():
        return jsonify({"items": [], "unread_count": 0, "limit": limit, "offset": offset, "has_more": False})

    conversation_query = (
        MobileUserConversation.query
        .join(
            BusinessConnection,
            BusinessConnection.id == MobileUserConversation.business_connection_id,
        )
        .join(Module, Module.id == BusinessConnection.module_id)
        .filter(
            MobileUserConversation.organization_id == user.organization_id,
            BusinessConnection.organization_id == user.organization_id,
            BusinessConnection.status == ConnectionStatus.ACTIVE,
            Module.id == property_module.id,
        )
    )
    if property_ids is not None:
        conversation_query = (
            conversation_query
            .join(
                Tenant,
                (Tenant.connection_id == BusinessConnection.id)
                & (Tenant.organization_id == user.organization_id),
            )
            .join(PropertyLease, PropertyLease.tenant_id == Tenant.id)
            .filter(
                PropertyLease.property_id.in_(property_ids),
                db.func.lower(PropertyLease.status).in_(("active", "expiring_soon")),
            )
            .distinct()
        )
    rows = conversation_query.order_by(
        MobileUserConversation.updated_at.desc()
    ).offset(offset).limit(limit).all()
    visible = []
    for conversation in rows:
        allowed, context = staff_can_access_customer_conversation(
            user, conversation, "messages.view"
        )
        if allowed:
            visible.append((conversation, context))
    selected = visible
    selected_ids = [conversation.id for conversation, _ in selected]
    latest_rows = []
    if selected_ids:
        latest_message_ids = (
            db.session.query(db.func.max(MobileUserMessage.id).label("message_id"))
            .filter(MobileUserMessage.conversation_id.in_(selected_ids))
            .group_by(MobileUserMessage.conversation_id)
            .subquery()
        )
        latest_rows = MobileUserMessage.query.filter(
            MobileUserMessage.id.in_(db.select(latest_message_ids.c.message_id))
        ).all()
    latest_by_conversation = {
        row.conversation_id: row for row in latest_rows
    }
    read_cursors = _customer_message_read_cursors(user)
    unread_conversation_ids = [
        conversation.id
        for conversation, _context in selected
        if _customer_message_is_unread(
            conversation, latest_by_conversation.get(conversation.id), read_cursors
        )
    ]
    return jsonify({
        "items": [
            {
                "conversation_id": conversation.id,
                "tenant_id": context["tenant"].id,
                "property_id": context["property"].id,
                "customer_name": context["tenant"].legal_name,
                "business_name": context["connection"].organization.name,
                "property_name": context["property"].name,
                "unit_number": context["lease"].unit.unit_number,
                "last_message": (
                    latest_by_conversation[conversation.id].body
                    if conversation.id in latest_by_conversation else ""
                ),
                "last_message_at": (
                    _customer_message_isoformat(latest_by_conversation[conversation.id].created_at)
                    if conversation.id in latest_by_conversation else None
                ),
                "updated_at": _customer_message_isoformat(conversation.updated_at),
                "unread": conversation.id in unread_conversation_ids,
            }
            for conversation, context in selected
        ],
        "unread_count": len(unread_conversation_ids),
        "limit": limit,
        "offset": offset,
        "has_more": len(rows) == limit,
    })


@dashboard_bp.post("/api/messages/inbox/open")
def open_customer_message_conversation_api():
    """Open or create the existing message thread for an active mobile tenant."""
    user = g.dashboard_user
    if not _customer_message_permission(user, "messages.view") or not _customer_message_permission(user, "messages.send"):
        return jsonify({"status": "error", "message": "You do not have permission to message tenants."}), 403
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"status": "error", "message": "Submit tenant and property details as JSON."}), 400

    tenant_ref = data.get("tenant_id")
    if tenant_ref in (None, ""):
        return jsonify({"status": "error", "message": "A tenant is required."}), 400
    tenant = PropertyTenant.query.filter_by(
        organization_id=user.organization_id,
        public_id=str(tenant_ref),
    ).first()
    if tenant is None:
        try:
            tenant = PropertyTenant.query.filter_by(
                id=int(tenant_ref), organization_id=user.organization_id,
            ).first()
        except (TypeError, ValueError):
            tenant = None
    if tenant is None or tenant.mobile_user_id is None or tenant.connection_id is None:
        return jsonify({"status": "error", "message": "This tenant has no active UOMS mobile connection."}), 404

    lease = active_lease_for_tenant(tenant)
    if lease is None or lease.property is None or lease.unit is None:
        return jsonify({"status": "error", "message": "Messaging is available only for an active tenancy."}), 404
    property_ref = str(data.get("property_id") or "")
    if property_ref:
        property_matches = lease.property.public_id == property_ref
        if not property_matches and property_ref.startswith("prop-"):
            try:
                property_matches = lease.property.id == int(property_ref[5:])
            except (TypeError, ValueError):
                property_matches = False
        if not property_matches:
            return jsonify({"status": "error", "message": "The tenant is not active at this property."}), 404

    property_module = Module.query.filter_by(name="Property Management").first()
    connection = BusinessConnection.query.filter_by(
        id=tenant.connection_id,
        organization_id=user.organization_id,
        module_id=property_module.id if property_module else None,
        mobile_user_id=tenant.mobile_user_id,
        status=ConnectionStatus.ACTIVE,
    ).first() if property_module else None
    if connection is None:
        return jsonify({"status": "error", "message": "This tenant has no active property connection."}), 404

    conversation = MobileUserConversation.query.filter_by(
        mobile_user_id=tenant.mobile_user_id,
        organization_id=user.organization_id,
        business_connection_id=connection.id,
    ).first()
    try:
        if conversation is None:
            conversation = MobileUserConversation(
                mobile_user_id=tenant.mobile_user_id,
                organization_id=user.organization_id,
                business_connection_id=connection.id,
            )
            db.session.add(conversation)
            db.session.flush()
        allowed, context = staff_can_access_customer_conversation(
            user, conversation, "messages.send"
        )
        if not allowed or context["property"].id != lease.property.id:
            db.session.rollback()
            return jsonify({"status": "error", "message": "You do not have access to this tenant conversation."}), 404
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to open a tenant message conversation.")
        return jsonify({"status": "error", "message": "The tenant conversation could not be opened."}), 500
    return jsonify({"conversation_id": conversation.id})


@dashboard_bp.get("/api/messages/inbox/<int:conversation_id>")
def customer_message_conversation_api(conversation_id):
    user = g.dashboard_user
    if not _customer_message_permission(user, "messages.view"):
        return jsonify({"status": "error", "message": "You do not have permission to view customer messages."}), 403
    conversation, context = _customer_message_conversation(
        user, conversation_id, "messages.view"
    )
    if conversation is None:
        return jsonify({"status": "error", "message": "Conversation not found."}), 404
    try:
        limit = int(request.args.get("limit", "100"))
        offset = int(request.args.get("offset", "0"))
    except (TypeError, ValueError):
        return jsonify({"status": "error", "message": "Message limit and offset must be numeric."}), 400
    if not 1 <= limit <= 200 or not 0 <= offset <= 100000:
        return jsonify({"status": "error", "message": "Message pagination is outside the permitted range."}), 400
    query = MobileUserMessage.query.filter_by(conversation_id=conversation.id)
    total = query.count()
    messages = query.order_by(
        MobileUserMessage.created_at.desc(), MobileUserMessage.id.desc()
    ).offset(offset).limit(limit).all()
    return jsonify({
        "conversation": {
            "conversation_id": conversation.id,
            "tenant_id": context["tenant"].id,
            "property_id": context["property"].id,
            "customer_name": context["tenant"].legal_name,
            "business_name": context["connection"].organization.name,
            "property_name": context["property"].name,
            "unit_number": context["lease"].unit.unit_number,
        },
        "items": [
            {
                "message_id": message.id,
                "sender_is_customer": message.sender_mobile_user_id is not None,
                "body": message.body,
                "created_at": _customer_message_isoformat(message.created_at),
            }
            for message in reversed(messages)
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(messages) < total,
    })


@dashboard_bp.post("/api/messages/inbox/<int:conversation_id>/read")
def mark_customer_message_conversation_read_api(conversation_id):
    user = g.dashboard_user
    if not _customer_message_permission(user, "messages.view"):
        return jsonify({"status": "error", "message": "You do not have permission to view customer messages."}), 403
    conversation, _context = _customer_message_conversation(
        user, conversation_id, "messages.view"
    )
    if conversation is None:
        return jsonify({"status": "error", "message": "Conversation not found."}), 404
    latest_message_id = db.session.query(db.func.max(MobileUserMessage.id)).filter_by(
        conversation_id=conversation.id
    ).scalar()
    if latest_message_id is None:
        return jsonify({"conversation_id": conversation.id, "unread": False})
    preference = _settings_user_preference(user)
    raw_settings = preference.notification_preferences
    settings = dict(raw_settings) if isinstance(raw_settings, dict) else {}
    cursors = settings.get("customer_message_reads", {})
    cursors = dict(cursors) if isinstance(cursors, dict) else {}
    cursors[str(conversation.id)] = int(latest_message_id)
    while len(cursors) > 500:
        cursors.pop(next(iter(cursors)))
    settings["customer_message_reads"] = cursors
    preference.notification_preferences = settings
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to mark a tenant conversation as read.")
        return jsonify({"status": "error", "message": "The conversation read state could not be saved."}), 500
    return jsonify({"conversation_id": conversation.id, "unread": False})


@dashboard_bp.post("/api/messages/inbox/<int:conversation_id>")
def reply_to_customer_message_api(conversation_id):
    user = g.dashboard_user
    if not _customer_message_permission(user, "messages.view") or not _customer_message_permission(user, "messages.send"):
        return jsonify({"status": "error", "message": "You do not have permission to reply to customer messages."}), 403
    conversation, _context = _customer_message_conversation(
        user, conversation_id, "messages.send"
    )
    if conversation is None:
        return jsonify({"status": "error", "message": "Conversation not found."}), 404
    data = request.get_json(silent=True)
    body = data.get("body") if isinstance(data, dict) else None
    if not isinstance(body, str) or not body.strip() or len(body.strip()) > 4000:
        return jsonify({"status": "error", "message": "Message body must contain 1 to 4000 characters."}), 400
    message = MobileUserMessage(
        conversation_id=conversation.id,
        sender_user_id=user.id,
        body=body.strip(),
    )
    db.session.add(message)
    conversation.updated_at = datetime.utcnow()
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Workspace reply to mobile customer could not be saved.")
        return jsonify({"status": "error", "message": "Unable to send the message."}), 500
    return jsonify({
        "message_id": message.id,
        "conversation_id": conversation.id,
        "sender_is_customer": False,
        "body": message.body,
        "created_at": _customer_message_isoformat(message.created_at),
    }), 201


@dashboard_bp.route("/dashboard", methods=["GET", "POST"])
#@login_required
def dashboard():
    global user_modules
    #user_modules = current_user.modules
    if request.method == "POST":
        return jsonify({"status": "error", "message": "Unknown dashboard action."}), 400

    user = g.dashboard_user
    org = user.organization_id
    workspace_owner = is_initial_workspace_owner(user)
    user_modules = _account_dashboard_modules(
        user,
        get_dashboard_modules(org, user),
    )
            
    organization = Organization.query.filter_by(id = org).first()
    billing_workspace = get_workspace_billing_context(user)
    show_billing_entry = not billing_workspace["has_subscription"]
    preference = UserPreference.query.filter_by(user_id=user.id).first()
    dashboard_view = _dashboard_view_for_user(
        user,
        organization,
        user_modules,
        preference,
    )

    initial_view = "home"
    selected_module = None

    if dashboard_view == ManagementScope.SINGLE_DOMAIN.value:
        if (
            workspace_owner
            and preference
            and preference.dashboard_view == ManagementScope.SINGLE_DOMAIN.value
        ):
            selected_module = next(
                (
                    item for item in user_modules
                    if item["id"] == preference.dashboard_module_id
                ),
                None,
            )
        if selected_module is None and user_modules:
            selected_module = user_modules[0]
        if user_modules:
            if selected_module and (
                show_billing_entry or selected_module["status"] == "Not Configured"
            ):
                initial_view = "configuration"
            elif selected_module and selected_module["status"] == "Configured":
                initial_view = "module"

    dashboard_permissions = set(workspace_permission_codes(user))
    if not workspace_owner and selected_module:
        dashboard_permissions = workspace_permission_codes_for_module(
            user,
            selected_module["id"],
        )

    home_data = (
        (
            _dashboard_home_data(org)
            if workspace_owner
            else _empty_dashboard_home_data()
        )
        if initial_view == "home" and not show_billing_entry and not selected_module
        else {}
    )

    return render_template(
        "dashboard.html",
        user_modules=user_modules,
        user=user,
        organization=organization,
        initial_view=initial_view,
        selected_module=selected_module,
        dashboard_view=dashboard_view,
        dashboard_management_scope=(
            getattr(organization.management_scope, "value", organization.management_scope)
            if workspace_owner
            else ManagementScope.SINGLE_DOMAIN.value
        ),
        account_single_domain=not workspace_owner,
        show_module_browse=workspace_owner,
        billing_workspace=billing_workspace,
        show_billing_entry=show_billing_entry,
        can_view_analytics=(
            "analytics.view" in dashboard_permissions
            and (
                workspace_owner
                or selected_module is not None
                and has_workspace_permission(
                    user,
                    "analytics.view",
                    module_id=selected_module["id"],
                )
            )
        ),
        workspace_permissions=dashboard_permissions,
        **home_data,
    )


@dashboard_bp.route("/dashboard/home-content", methods=["GET"])
def dashboard_home_content():
    user = g.dashboard_user
    organization = user.organization
    modules = get_dashboard_modules(user.organization_id, user)
    preference = UserPreference.query.filter_by(user_id=user.id).first()
    if _dashboard_view_for_user(user, organization, modules, preference) != ManagementScope.MULTI_DOMAIN.value:
        return jsonify({"status": "error", "message": "The multi-business workspace home is not enabled for this account."}), 409

    billing_workspace = get_workspace_billing_context(user)
    if not billing_workspace["has_subscription"]:
        return jsonify({"status": "error", "message": "Workspace billing must be active before loading the dashboard home."}), 402

    home_data = _dashboard_home_data(user.organization_id)

    return render_template(
        "dashboard/partials/home.html",
        user_modules=modules,
        show_module_browse=is_initial_workspace_owner(user),
        **home_data,
    )


@dashboard_bp.route("/logout")
def logout():
    # Clear the user's session
    session.clear()

    # Redirect to the home page
    return redirect(url_for("home.home"))


@dashboard_bp.route("/dashboard/users")
def dashboard_users():
    users = User.query.filter_by(organization_id=g.dashboard_user.organization_id).all()

    return render_template("partials/users.html", users=users)

@dashboard_bp.route("/dashboard/settings")
def dashboard_settings():
    user = g.dashboard_user
    organization = user.organization
    modules = _account_dashboard_modules(
        user,
        get_dashboard_modules(user.organization_id, user),
    )
    preference = UserPreference.query.filter_by(user_id=user.id).first()
    return render_template(
        "partials/settings.html",
        user=user,
        organization=organization,
        settings_preference=preference,
        settings_modules=modules,
        settings_business_types=BUSINESS_TYPES,
        settings_dashboard_view=_dashboard_view_for_user(
            user,
            organization,
            modules,
            preference,
        ),
        settings_is_owner=is_initial_workspace_owner(user),
    )


def _settings_user_preference(user):
    preference = UserPreference.query.filter_by(user_id=user.id).first()
    if preference is None:
        preference = UserPreference(user_id=user.id)
        db.session.add(preference)
        db.session.flush()
    return preference


def _settings_json_error(message, status=400):
    db.session.rollback()
    return jsonify({"status": "error", "message": message}), status


@dashboard_bp.route("/dashboard/settings/api", methods=["GET", "POST"])
def settings_api():
    user = g.dashboard_user
    organization = user.organization
    preference = UserPreference.query.filter_by(user_id=user.id).first()
    if request.method == "GET":
        is_owner = is_initial_workspace_owner(user)
        modules = _account_dashboard_modules(
            user,
            get_dashboard_modules(user.organization_id, user),
        )
        dashboard_view = _dashboard_view_for_user(
            user,
            organization,
            modules,
            preference,
        )
        dashboard_module_id = None
        if (
            is_owner
            and preference
            and preference.dashboard_view == ManagementScope.SINGLE_DOMAIN.value
            and preference.dashboard_module_id in {module["id"] for module in modules}
        ):
            dashboard_module_id = preference.dashboard_module_id
        elif dashboard_view == ManagementScope.SINGLE_DOMAIN.value and len(modules) == 1:
            dashboard_module_id = modules[0]["id"]
        notification_preferences = {
            "email": True,
            "system_alerts": True,
            "push": False,
            **(preference.notification_preferences if preference else {}),
        }
        return jsonify({
            "status": "success",
            "data": {
                "dashboard_view": dashboard_view,
                "dashboard_module_id": dashboard_module_id,
                "remember_me": bool(preference and preference.remember_me and is_owner),
                "two_factor_enabled": bool(user.two_factor_enabled),
                "notification_preferences": notification_preferences,
                "organization": {
                    "name": organization.name,
                    "business_type": organization.business_type,
                    "registration_number": organization.registration_number or "",
                    "website": organization.website or "",
                    "management_scope": (
                        getattr(organization.management_scope, "value", organization.management_scope)
                        if is_owner
                        else ManagementScope.SINGLE_DOMAIN.value
                    ),
                },
                "modules": modules,
                "is_initial_workspace_owner": is_owner,
            },
        })

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _settings_json_error("Submit settings as a JSON object.")
    owner_settings = {
        "dashboard_view",
        "management_scope",
        "dashboard_module_id",
        "single_domain_module_id",
        "confirm_single_domain",
        "remember_me",
    }
    if owner_settings & payload.keys() and not is_initial_workspace_owner(user):
        return _settings_json_error(
            "Only the initial workspace owner can configure dashboard and sign-in preferences.",
            403,
        )

    try:
        preference = _settings_user_preference(user)
        if "dashboard_view" in payload or "management_scope" in payload:
            dashboard_view = payload.get("dashboard_view", payload.get("management_scope"))
            if dashboard_view not in {
                ManagementScope.SINGLE_DOMAIN.value,
                ManagementScope.MULTI_DOMAIN.value,
            }:
                return _settings_json_error("Choose a valid dashboard view.")
            if dashboard_view == ManagementScope.SINGLE_DOMAIN.value:
                modules = get_dashboard_modules(user.organization_id, user)
                try:
                    raw_module_id = payload.get(
                        "dashboard_module_id",
                        payload.get("single_domain_module_id"),
                    )
                    module_id = (
                        None
                        if isinstance(raw_module_id, bool)
                        else int(raw_module_id)
                    )
                except (TypeError, ValueError):
                    module_id = None
                allowed_ids = {module["id"] for module in modules}
                if module_id not in allowed_ids:
                    return _settings_json_error(
                        "Select an enabled module for your single-module dashboard."
                    )

                current_view = _dashboard_view_for_user(
                    user,
                    organization,
                    modules,
                    preference,
                )
                current_module_id = None
                if (
                    preference.dashboard_view == ManagementScope.SINGLE_DOMAIN.value
                    and preference.dashboard_module_id in allowed_ids
                ):
                    current_module_id = preference.dashboard_module_id
                elif (
                    current_view == ManagementScope.SINGLE_DOMAIN.value
                    and len(modules) == 1
                ):
                    current_module_id = modules[0]["id"]
                if (
                    len(modules) > 1
                    and (current_view != dashboard_view or current_module_id != module_id)
                    and payload.get("confirm_single_domain") is not True
                ):
                    return _settings_json_error(
                        "Confirm that this single-module dashboard applies only to your account; other users and enabled modules will remain unchanged.",
                        409,
                    )
                preference.dashboard_module_id = module_id
            preference.dashboard_view = dashboard_view

        if "remember_me" in payload:
            if not isinstance(payload["remember_me"], bool):
                return _settings_json_error("Remember-me setting must be true or false.")
            preference.remember_me = payload["remember_me"]

        if "notification_preferences" in payload:
            values = payload["notification_preferences"]
            allowed = {"email", "system_alerts", "push"}
            if (
                not isinstance(values, dict)
                or set(values) - allowed
                or any(not isinstance(value, bool) for value in values.values())
            ):
                return _settings_json_error("Notification preferences are invalid.")
            current = {
                "email": True,
                "system_alerts": True,
                "push": False,
                **(preference.notification_preferences or {}),
            }
            current.update(values)
            preference.notification_preferences = current

        organization_changed = False
        if "organization" in payload:
            if not is_initial_workspace_owner(user):
                return _settings_json_error("Only the initial workspace owner can reconfigure organization settings.", 403)
            organization_values = payload.get("organization", {})
            if not isinstance(organization_values, dict):
                return _settings_json_error("Organization settings must be an object.")
            name = organization_values.get("name", organization.name)
            business_type = organization_values.get("business_type", organization.business_type)
            registration_number = organization_values.get("registration_number", organization.registration_number)
            website = organization_values.get("website", organization.website)
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 150:
                return _settings_json_error("Organization name must contain 1 to 150 characters.")
            if not isinstance(business_type, str) or len(business_type.strip()) > 100:
                return _settings_json_error("Business type is invalid.")
            business_type = business_type.strip()
            if not business_type:
                business_type = organization.business_type
            if business_type not in BUSINESS_TYPES and business_type != organization.business_type:
                return _settings_json_error("Choose a valid business type.")
            if registration_number is not None and (not isinstance(registration_number, str) or len(registration_number) > 100):
                return _settings_json_error("Registration number is invalid.")
            if website is not None and (not isinstance(website, str) or len(website) > 255):
                return _settings_json_error("Website is invalid.")
            old_values = (
                organization.name,
                organization.business_type,
                organization.registration_number,
                organization.website,
            )
            organization.name = name.strip()
            organization.business_type = business_type
            organization.registration_number = registration_number.strip() or None if isinstance(registration_number, str) else None
            organization.website = website.strip() or None if isinstance(website, str) else None
            organization_changed = old_values != (
                organization.name,
                organization.business_type,
                organization.registration_number,
                organization.website,
            )
            if organization_changed:
                event = WorkspaceNotification(
                    organization_id=organization.id,
                    actor_user_id=user.id,
                    event_type="organization.settings_changed",
                    message=f"Workspace configuration changed by {user.name}.",
                    details={
                        "organization_name": organization.name,
                        "business_type": organization.business_type,
                    },
                )
                db.session.add(event)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return _settings_json_error("Registration number is already in use.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save workspace settings.")
        return _settings_json_error("Unable to save settings.", 500)

    if "remember_me" in payload:
        session.permanent = preference.remember_me
    modules = _account_dashboard_modules(
        user,
        get_dashboard_modules(user.organization_id, user),
    )
    return jsonify({
        "status": "success",
        "message": "Settings saved.",
        "data": {
            "dashboard_view": _dashboard_view_for_user(
                user,
                organization,
                modules,
                preference,
            ),
            "dashboard_module_id": (
                preference.dashboard_module_id
                if is_initial_workspace_owner(user)
                and preference.dashboard_view == ManagementScope.SINGLE_DOMAIN.value
                else (
                    None
                    if is_initial_workspace_owner(user)
                    else single_account_module_id(
                        user,
                        [module["id"] for module in modules],
                    )
                )
            ),
            "management_scope": getattr(
                organization.management_scope, "value", organization.management_scope
            ) if is_initial_workspace_owner(user) else ManagementScope.SINGLE_DOMAIN.value,
        },
    })


@dashboard_bp.route("/dashboard/settings/organization/delete", methods=["POST"])
def delete_organization():
    user = g.dashboard_user
    if not is_initial_workspace_owner(user):
        return _settings_json_error(
            "Only the initial workspace owner can delete this organization.", 403
        )

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _settings_json_error("Submit organization deletion details as JSON.")

    organization = user.organization
    confirmation_name = payload.get("organization_name")
    current_password = payload.get("current_password")
    if not isinstance(confirmation_name, str) or confirmation_name.strip() != organization.name:
        return _settings_json_error(
            "Enter the exact workspace name to confirm deletion.", 400
        )
    if not isinstance(current_password, str) or not check_password_hash(
        user.password_hash, current_password
    ):
        return _settings_json_error("Current password is incorrect.", 403)

    organization_id = organization.id
    property_image_urls = []
    for property_row in Property.query.filter_by(organization_id=organization_id).all():
        property_image_urls.extend((property_row.image, property_row.viewing_image))
        for image in property_row.images or []:
            property_image_urls.append(
                image.get("url") if isinstance(image, dict) else image
            )
        for unit in PropertyUnit.query.filter_by(property_id=property_row.id).all():
            property_image_urls.extend(unit.images or [])
    construction_site_ids = [
        str(row[0]) for row in db.session.query(ConstructionSite.id).filter_by(
            organization_id=organization_id
        ).all()
    ]
    try:
        # Reuse the module lifecycle cleanup so dependent property, retail,
        # construction, branch, connection, and conversation records are
        # removed in their established dependency order before the workspace.
        from .workspace_modules import _permanently_delete_module_data

        connection_ids = [
            str(row[0]) for row in db.session.query(BusinessConnection.id).filter_by(
                organization_id=organization_id
            ).all()
        ]
        if connection_ids:
            MobileUserNotification.query.filter(
                MobileUserNotification.details["business_connection_id"].as_string().in_(connection_ids)
            ).delete(synchronize_session=False)

        for module in Module.query.order_by(Module.id.asc()).all():
            _permanently_delete_module_data(organization_id, module)

        db.session.delete(organization)
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception(
            "Workspace deletion failed for organization %s.", organization_id
        )
        return _settings_json_error(
            "Workspace deletion could not be completed. No changes were saved.", 500
        )

    try:
        from .real_estate import delete_uploaded_images

        image_failures = delete_uploaded_images(
            [url for url in property_image_urls if isinstance(url, str) and url]
        )
        if image_failures:
            current_app.logger.warning(
                "Workspace %s was deleted, but %s property upload(s) could not be removed.",
                organization_id,
                len(image_failures),
            )
    except Exception:
        current_app.logger.exception(
            "Workspace %s was deleted, but property upload cleanup failed.",
            organization_id,
        )

    configured_upload_root = current_app.config.get("UOMS_UPLOAD_ROOT")
    construction_upload_root = (
        Path(configured_upload_root).resolve() / "construction"
        if configured_upload_root
        else Path(current_app.instance_path).resolve() / "uploads" / "construction"
    ).resolve()
    for site_id in construction_site_ids:
        if Path(site_id).name != site_id or site_id in {"", ".", ".."}:
            continue
        site_upload_dir = construction_upload_root / site_id
        try:
            if site_upload_dir.is_symlink():
                site_upload_dir.unlink()
            elif site_upload_dir.is_dir():
                shutil.rmtree(site_upload_dir)
        except OSError:
            current_app.logger.exception(
                "Workspace %s was deleted, but uploads for construction site %s could not be removed.",
                organization_id,
                site_id,
            )

    session.clear()
    return jsonify({
        "status": "success",
        "message": "Workspace and its associated data were deleted.",
        "redirect_url": url_for("home.home"),
    })


@dashboard_bp.route("/dashboard/settings/api/notifications", methods=["GET"])
def settings_notifications():
    user = g.dashboard_user
    rows = WorkspaceNotification.query.filter_by(
        organization_id=user.organization_id,
    ).order_by(WorkspaceNotification.id.desc()).limit(50).all()
    return jsonify({
        "status": "success",
        "data": [{
            "id": row.id,
            "event_type": row.event_type,
            "message": row.message,
            "details": row.details,
            "created_at": row.created_at.isoformat(),
        } for row in rows],
    })


@dashboard_bp.route("/dashboard/api/property-availability-requests", methods=["GET"])
def property_availability_notifications():
    """List requests only for properties visible to this workspace user."""
    user = g.dashboard_user
    module = Module.query.filter_by(name="Property Management").first()
    if module is None:
        return jsonify({"items": []})

    visible_ids = accessible_resource_ids(
        user, "property.properties.view", module.id, "property"
    )
    query = (
        PropertyAvailabilityRequest.query
        .join(Property, Property.id == PropertyAvailabilityRequest.property_id)
        .options(
            joinedload(PropertyAvailabilityRequest.property),
            joinedload(PropertyAvailabilityRequest.unit),
        )
        .filter(
            Property.organization_id == user.organization_id,
            PropertyAvailabilityRequest.status == "requested",
        )
    )
    if visible_ids is not None:
        if not visible_ids:
            return jsonify({"items": []})
        query = query.filter(PropertyAvailabilityRequest.property_id.in_(visible_ids))

    requests = query.order_by(
        PropertyAvailabilityRequest.created_at.desc(),
        PropertyAvailabilityRequest.id.desc(),
    ).limit(50).all()
    return jsonify({
        "items": [
            {
                "id": row.public_id,
                "property_id": row.property_id,
                "property_name": row.property.name,
                "unit_id": row.unit.public_id,
                "unit_number": row.unit.unit_number,
                "unit_type": row.unit.unit_type,
                "requester_name": row.requester_name,
                "requester_phone": row.requester_phone,
                "requester_email": row.requester_email,
                "created_at": row.created_at.isoformat(),
                "can_decide": has_workspace_permission(
                    user,
                    "property.leases.create",
                    module_id=module.id,
                    resource_type="property",
                    resource_id=row.property_id,
                ),
            }
            for row in requests
        ]
    })


@dashboard_bp.route("/dashboard/api/mobile-connection-requests", methods=["GET"])
def mobile_connection_notifications():
    """Show customer connection requests to staff who can manage customers."""
    user = g.dashboard_user
    if not has_workspace_permission(user, "customers.create"):
        return jsonify({"items": []})
    legacy_rows = MobileBusinessJoinRequest.query.filter_by(
        organization_id=user.organization_id,
        status="pending",
    ).order_by(
        MobileBusinessJoinRequest.created_at.desc(),
        MobileBusinessJoinRequest.id.desc(),
    ).limit(50).all()
    mobile_rows = MobileUserBusinessJoinRequest.query.filter_by(
        organization_id=user.organization_id,
        status="pending",
    ).order_by(
        MobileUserBusinessJoinRequest.created_at.desc(),
        MobileUserBusinessJoinRequest.id.desc(),
    ).limit(50).all()
    rows = sorted(
        [*legacy_rows, *mobile_rows],
        key=lambda item: (item.created_at, item.id),
        reverse=True,
    )[:50]
    decisions = WorkspaceNotification.query.filter(
        WorkspaceNotification.organization_id == user.organization_id,
        WorkspaceNotification.event_type.in_((
            "mobile.connection_accepted",
            "mobile.connection_declined",
            "mobile.invitation_accepted",
        )),
    ).order_by(
        WorkspaceNotification.created_at.desc(),
        WorkspaceNotification.id.desc(),
    ).limit(10).all()
    request_details = {}
    request_notifications = WorkspaceNotification.query.filter_by(
        organization_id=user.organization_id,
        event_type="mobile.connection_requested",
    ).order_by(
        WorkspaceNotification.created_at.desc(),
        WorkspaceNotification.id.desc(),
    ).limit(100).all()
    for notification in request_notifications:
        details = notification.details if isinstance(notification.details, dict) else {}
        request_id = details.get("request_id")
        if request_id and request_id not in request_details:
            request_details[request_id] = details
    return jsonify({"items": [{
        "id": row.public_id,
        "customer_name": row.mobile_user.full_name if isinstance(row, MobileUserBusinessJoinRequest) else row.user.name,
        "customer_phone": (
            request_details.get(row.public_id, {}).get("customer_phone")
            if isinstance(row, MobileUserBusinessJoinRequest)
            else row.user.phone
        ) or (row.mobile_user.phone if isinstance(row, MobileUserBusinessJoinRequest) else "") or "",
        "customer_email": (
            request_details.get(row.public_id, {}).get("customer_email")
            if isinstance(row, MobileUserBusinessJoinRequest)
            else row.user.email
        ) or (row.mobile_user.email if isinstance(row, MobileUserBusinessJoinRequest) else None),
        "created_at": row.created_at.isoformat(),
    } for row in rows], "events": [{
        "id": row.id,
        "event_type": row.event_type,
        "message": row.message,
        "created_at": row.created_at.isoformat(),
    } for row in decisions]})


@dashboard_bp.route(
    "/dashboard/api/mobile-connection-requests/<string:request_public_id>/decision",
    methods=["POST"],
)
def decide_mobile_connection_request(request_public_id):
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"error": "This request could not be verified."}), 400
    user = g.dashboard_user
    if not has_workspace_permission(user, "customers.create"):
        return jsonify({"error": "Connection requests are unavailable."}), 404
    payload = request.get_json(silent=True)
    decision = payload.get("decision") if isinstance(payload, dict) else None
    if decision not in {"accept", "decline"}:
        return jsonify({"error": "Choose whether to accept or decline."}), 400
    row = MobileUserBusinessJoinRequest.query.filter_by(
        public_id=request_public_id,
        organization_id=user.organization_id,
        status="pending",
    ).first()
    is_mobile_customer = row is not None
    if row is None:
        row = MobileBusinessJoinRequest.query.filter_by(
            public_id=request_public_id,
            organization_id=user.organization_id,
            status="pending",
        ).first()
    customer = (row.mobile_user if is_mobile_customer else row.user) if row is not None else None
    if row is None or customer is None:
        return jsonify({"error": "Connection request not found."}), 404

    approved = decision == "accept"
    message = (
        f"{user.name} approved your request to join {row.organization.name}."
        if approved
        else f"{user.name} declined your request to join {row.organization.name}."
    )
    if approved:
        modules = (
            Module.query.join(OrganizationModule, OrganizationModule.module_id == Module.id)
            .filter(
                OrganizationModule.organization_id == row.organization_id,
                OrganizationModule.status.in_((ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)),
                or_(OrganizationModule.expires_at.is_(None), OrganizationModule.expires_at > datetime.utcnow()),
                Module.status == ModuleStatus.ACTIVE,
            ).all()
        )
        if not modules:
            return jsonify({"error": "This business has no active customer service."}), 409
        identity_filter = (
            {"mobile_user_id": row.mobile_user_id}
            if is_mobile_customer
            else {"user_id": row.user_id}
        )
        active_tenant = active_tenant_for_identity(
            row.organization_id,
            user_id=row.user_id if not is_mobile_customer else None,
            mobile_user_id=row.mobile_user_id if is_mobile_customer else None,
        )
        property_modules = [
            module for module in modules
            if (module.name or "").strip().casefold() == "property management"
        ]
        if property_modules and active_tenant is None and len(modules) == 1:
            return jsonify({
                "error": "Property connections become available after the customer has an active lease."
            }), 409
        for module in modules:
            is_property_module = (
                (module.name or "").strip().casefold() == "property management"
            )
            if is_property_module:
                # Property access comes from an assigned lease. A generic
                # join approval must never create a tenant connection by itself.
                if active_tenant is None or active_lease_for_tenant(active_tenant) is None:
                    continue
                connection = (
                    db.session.get(BusinessConnection, active_tenant.connection_id)
                    if active_tenant.connection_id else None
                )
                if connection is not None and (
                    connection.organization_id != row.organization_id
                    or connection.module_id != module.id
                    or connection.user_id != (None if is_mobile_customer else row.user_id)
                    or connection.mobile_user_id != (row.mobile_user_id if is_mobile_customer else None)
                ):
                    connection = None
                if connection is None:
                    connection = BusinessConnection.query.filter_by(
                        organization_id=row.organization_id,
                        **identity_filter,
                        module_id=module.id,
                    ).first()
                if connection is None:
                    connection = BusinessConnection(
                        organization_id=row.organization_id,
                        **identity_filter,
                        module_id=module.id,
                        relationship_type="tenant",
                        status=ConnectionStatus.ACTIVE,
                    )
                    db.session.add(connection)
                    db.session.flush()
                else:
                    connection.status = ConnectionStatus.ACTIVE
                    connection.relationship_type = "tenant"
                active_tenant.connection_id = connection.id
                continue

            connection = BusinessConnection.query.filter_by(
                organization_id=row.organization_id,
                **identity_filter,
                module_id=module.id,
                status=ConnectionStatus.ACTIVE,
            ).first()
            if connection is None:
                connection = BusinessConnection(
                    organization_id=row.organization_id,
                    **identity_filter,
                    module_id=module.id,
                    relationship_type="customer",
                    status=ConnectionStatus.ACTIVE,
                )
                db.session.add(connection)
            elif connection.relationship_type != "tenant":
                connection.relationship_type = "customer"
    row.status = "accepted" if approved else "declined"
    row.decision_message = message
    row.decided_by_user_id = user.id
    row.decided_at = datetime.utcnow()
    notification_model = MobileUserNotification if is_mobile_customer else MobileCustomerNotification
    db.session.add(notification_model(
        **({"mobile_user_id": row.mobile_user_id} if is_mobile_customer else {"user_id": row.user_id}),
        title="Business connection approved" if approved else "Business connection declined",
        body=(
            f"You can now connect with {row.organization.name}."
            if approved
            else f"{row.organization.name} declined your connection request."
        ),
        notification_type="invitation",
        details={
            "business_id": f"BUS-{row.organization_id:06d}",
            "request_id": row.public_id,
            "status": row.status,
        },
    ))
    db.session.add(WorkspaceNotification(
        organization_id=row.organization_id,
        actor_user_id=user.id,
        event_type="mobile.connection_accepted" if approved else "mobile.connection_declined",
        message=(
            f"{user.name} approved {customer.full_name if is_mobile_customer else customer.name}'s mobile connection request."
            if approved
            else f"{user.name} declined {customer.full_name if is_mobile_customer else customer.name}'s mobile connection request."
        ),
        details={
            "request_id": row.public_id,
            "customer_mobile_user_id": row.mobile_user_id if is_mobile_customer else None,
            "customer_user_id": None if is_mobile_customer else row.user_id,
        },
    ))
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save a mobile connection request decision.")
        return jsonify({"error": "The decision could not be saved. Try again."}), 500
    return jsonify({"id": row.public_id, "status": row.status, "message": message})


@dashboard_bp.route(
    "/dashboard/api/property-availability-requests/<string:request_public_id>/decision",
    methods=["POST"],
)
def decide_property_availability_request(request_public_id):
    """Set an availability decision after checking access to its property."""
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"error": "This request could not be verified."}), 400
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Submit a decision as JSON."}), 400
    decision = payload.get("decision")
    if decision not in {"available", "not_available"}:
        return jsonify({"error": "Choose available or not available."}), 400

    row = PropertyAvailabilityRequest.query.filter_by(
        public_id=request_public_id
    ).first()
    user = g.dashboard_user
    module = Module.query.filter_by(name="Property Management").first()
    if (
        row is None
        or row.property.organization_id != user.organization_id
        or module is None
        or not has_workspace_permission(
            user,
            "property.leases.create",
            module_id=module.id,
            resource_type="property",
            resource_id=row.property_id,
        )
    ):
        return jsonify({"error": "Availability request not found."}), 404
    if row.status != "requested":
        return jsonify({"error": "This availability request has already been reviewed."}), 409

    if decision == "available":
        active_lease = PropertyLease.query.filter(
            PropertyLease.unit_id == row.unit_id,
            PropertyLease.status.in_(("active", "expiring_soon")),
        ).first()
        if (
            active_lease is not None
            or row.unit.status.casefold() not in {"vacant", "available"}
        ):
            return jsonify({"error": "This unit is no longer vacant."}), 409

    row.status = decision
    row.reviewed_by_user_id = user.id
    row.decision_message = (
        "The unit is available. The customer is ready for assignment in People / Customers."
        if decision == "available"
        else "The unit is not available."
    )
    row.decided_at = datetime.utcnow()
    if row.requester_user_id or row.requester_mobile_user_id:
        notification_model = MobileUserNotification if row.requester_mobile_user_id else MobileCustomerNotification
        db.session.add(notification_model(
            **(
                {"mobile_user_id": row.requester_mobile_user_id}
                if row.requester_mobile_user_id
                else {"user_id": row.requester_user_id}
            ),
            title="Rental unit available" if decision == "available" else "Rental request declined",
            body=row.decision_message,
            notification_type="rentalAvailability",
            details={
                "request_id": row.public_id,
                "status": decision,
                "property_name": row.property.name,
                "unit_number": row.unit.unit_number,
            },
        ))
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception(
            "Unable to save availability decision %s for request %s.",
            decision,
            request_public_id,
        )
        return jsonify({"error": "The availability decision could not be saved."}), 500
    return jsonify({
        "id": row.public_id,
        "status": row.status,
        "message": row.decision_message,
    })


@dashboard_bp.route("/dashboard/settings/password", methods=["POST"])
def settings_password():
    user = g.dashboard_user
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return _settings_json_error("Submit password details as a JSON object.")
    current_password = payload.get("current_password")
    new_password = payload.get("new_password")
    confirm_password = payload.get("confirm_password")
    if not isinstance(current_password, str) or not check_password_hash(user.password_hash, current_password):
        return _settings_json_error("Current password is incorrect.", 403)
    if not isinstance(new_password, str) or len(new_password) < 8:
        return _settings_json_error("New password must contain at least 8 characters.")
    if confirm_password is not None and confirm_password != new_password:
        return _settings_json_error("The new password and confirmation do not match.")
    if current_password == new_password:
        return _settings_json_error("Choose a password different from your current password.")
    try:
        preference = _settings_user_preference(user)
        user.password_hash = generate_password_hash(new_password)
        preference.auth_version += 1
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Password update failed.")
        return _settings_json_error("Unable to update the password.", 500)
    session.clear()
    return jsonify({"status": "success", "message": "Password changed. Sign in again on your devices."})


@dashboard_bp.route("/dashboard/profile/password", methods=["POST"])
def profile_password():
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return _settings_json_error("This request could not be verified.", 400)
    payload = request.get_json(silent=True)
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("new_password"), str)
        or not isinstance(payload.get("confirm_password"), str)
        or payload["new_password"] != payload["confirm_password"]
    ):
        return _settings_json_error("The new password and confirmation do not match.")
    return settings_password()


@dashboard_bp.route("/dashboard/settings/two-factor/setup", methods=["POST"])
def settings_two_factor_setup():
    user = g.dashboard_user
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("current_password"), str):
        return _settings_json_error("Enter your current password to configure two-factor authentication.")
    if not check_password_hash(user.password_hash, payload["current_password"]):
        return _settings_json_error("Current password is incorrect.", 403)
    secret = totp_secret(current_app.config["SECRET_KEY"], user.id)
    label = quote(user.email)
    issuer = quote("UOMS")
    return jsonify({
        "status": "success",
        "data": {
            "secret": secret,
            "otpauth_uri": f"otpauth://totp/{issuer}:{label}?secret={secret}&issuer={issuer}&algorithm=SHA1&digits=6&period=30",
        },
    })


@dashboard_bp.route("/dashboard/settings/two-factor/enable", methods=["POST"])
def settings_two_factor_enable():
    user = g.dashboard_user
    payload = request.get_json(silent=True)
    code = payload.get("code") if isinstance(payload, dict) else None
    preference = _settings_user_preference(user)
    counter = matching_totp_counter(
        totp_secret(current_app.config["SECRET_KEY"], user.id),
        code,
        last_counter=preference.last_totp_counter,
    )
    if counter is None:
        db.session.rollback()
        return _settings_json_error("Authenticator code is invalid or has already been used.", 403)
    try:
        user.two_factor_enabled = True
        preference.last_totp_counter = counter
        preference.auth_version += 1
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Two-factor activation failed.")
        return _settings_json_error("Unable to enable two-factor authentication.", 500)
    session["auth_version"] = preference.auth_version
    return jsonify({"status": "success", "message": "Two-factor authentication enabled."})


@dashboard_bp.route("/dashboard/settings/two-factor/disable", methods=["POST"])
def settings_two_factor_disable():
    user = g.dashboard_user
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or not isinstance(payload.get("current_password"), str):
        return _settings_json_error("Enter your password and authenticator code.")
    if not check_password_hash(user.password_hash, payload["current_password"]):
        return _settings_json_error("Current password is incorrect.", 403)
    preference = _settings_user_preference(user)
    counter = matching_totp_counter(
        totp_secret(current_app.config["SECRET_KEY"], user.id),
        payload.get("code"),
        last_counter=preference.last_totp_counter,
    )
    if counter is None:
        db.session.rollback()
        return _settings_json_error("Authenticator code is invalid or has already been used.", 403)
    try:
        user.two_factor_enabled = False
        preference.last_totp_counter = counter
        preference.auth_version += 1
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Two-factor deactivation failed.")
        return _settings_json_error("Unable to disable two-factor authentication.", 500)
    session["auth_version"] = preference.auth_version
    return jsonify({"status": "success", "message": "Two-factor authentication disabled."})

@dashboard_bp.route("/dashboard/finance")
def dashboard_finance():
    return render_template("dashboard/partials/finance.html")

@dashboard_bp.route("/dashboard/profile", methods=["GET"])
def profile():
    user = g.dashboard_user
    role_label = "Workspace owner" if is_initial_workspace_owner(user) else "No role assigned"
    if (
        role_label != "Workspace owner"
        and user.employee is not None
        and user.employee.organization_id == user.organization_id
    ):
        role_names = []
        for assignment in user.employee.role_assignments:
            role = assignment.role
            if (
                assignment.is_active()
                and role is not None
                and role.status == RoleStatus.ACTIVE
                and role.organization_id in (None, user.organization_id)
                and role.name not in role_names
            ):
                role_names.append(role.name)
        if role_names:
            role_label = ", ".join(sorted(role_names, key=str.casefold))

    # Return only the profile partial
    return render_template(
        "dashboard/partials/profile.html",
        user=user,
        role_label=role_label,
    )


def _profile_upload_directory():
    configured_root = current_app.config.get("UOMS_UPLOAD_ROOT")
    upload_root = (
        Path(configured_root).expanduser().resolve()
        if configured_root
        else (Path(current_app.instance_path) / "uploads").resolve()
    )
    profiles = upload_root / "profiles"
    profiles.mkdir(parents=True, exist_ok=True)
    profiles = profiles.resolve()
    if profiles.parent != upload_root:
        raise RuntimeError("Profile upload directory must remain inside UOMS upload storage.")
    return profiles


def _profile_photo_path(user, directory):
    filename = user.profile_photo or ""
    if (
        not filename
        or Path(filename).name != filename
        or not filename.startswith(f"profile_{user.id}_")
    ):
        return None
    candidate = (directory / filename).resolve()
    if candidate.parent != directory or not candidate.is_file():
        return None
    return candidate


def _delete_profile_photo_file(user_id, filename, directory):
    if not filename or Path(filename).name != filename or not filename.startswith(f"profile_{user_id}_"):
        return
    candidate = (directory / filename).resolve()
    if candidate.parent == directory:
        try:
            candidate.unlink(missing_ok=True)
        except OSError:
            current_app.logger.warning("Could not remove replaced profile photo %s.", filename)


@dashboard_bp.route("/dashboard/profile/photo", methods=["GET", "POST", "DELETE"])
def profile_photo():
    user = g.dashboard_user
    try:
        directory = _profile_upload_directory()
    except (OSError, RuntimeError):
        current_app.logger.exception("Profile upload storage is unavailable.")
        return jsonify({"status": "error", "message": "Profile photo storage is unavailable."}), 500

    if request.method == "GET":
        photo_path = _profile_photo_path(user, directory)
        if photo_path is not None:
            return send_from_directory(directory, photo_path.name, max_age=0)
        return send_from_directory(dashboard_bp.static_folder, "profile.jpg", max_age=0)

    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"status": "error", "message": "This request could not be verified."}), 400

    old_filename = user.profile_photo
    if request.method == "DELETE":
        user.profile_photo = None
        try:
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Profile photo removal failed for user %s.", user.id)
            return jsonify({"status": "error", "message": "Unable to remove the profile photo."}), 500
        _delete_profile_photo_file(user.id, old_filename, directory)
        return jsonify({
            "status": "success",
            "message": "Profile photo removed.",
            "photo_url": url_for("dashboard.profile_photo", v=int(datetime.utcnow().timestamp())),
        })

    uploaded = request.files.get("profile_image")
    if uploaded is None or not uploaded.filename:
        return jsonify({"status": "error", "message": "Choose an image to upload."}), 400
    image_bytes = uploaded.stream.read(5 * 1024 * 1024 + 1)
    if len(image_bytes) > 5 * 1024 * 1024:
        return jsonify({"status": "error", "message": "Profile images must be 5 MB or smaller."}), 413
    image_type = None
    if image_bytes.startswith(b"\xff\xd8\xff"):
        image_type = ("jpg", "image/jpeg")
    elif image_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        image_type = ("png", "image/png")
    elif len(image_bytes) >= 12 and image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        image_type = ("webp", "image/webp")
    if image_type is None:
        return jsonify({"status": "error", "message": "Use a valid JPEG, PNG, or WebP image."}), 400

    filename = f"profile_{user.id}_{uuid.uuid4().hex}.{image_type[0]}"
    destination = directory / filename
    try:
        destination.write_bytes(image_bytes)
    except OSError:
        current_app.logger.exception("Profile photo upload failed for user %s.", user.id)
        return jsonify({"status": "error", "message": "Unable to save the profile photo."}), 500
    user.profile_photo = filename
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        destination.unlink(missing_ok=True)
        current_app.logger.exception("Profile photo update failed for user %s.", user.id)
        return jsonify({"status": "error", "message": "Unable to update the profile photo."}), 500
    _delete_profile_photo_file(user.id, old_filename, directory)
    return jsonify({
        "status": "success",
        "message": "Profile photo updated.",
        "photo_url": url_for("dashboard.profile_photo", v=int(datetime.utcnow().timestamp())),
    })


@dashboard_bp.route("/dashboard/profile/update", methods=["POST"])
def profile_update():
    if request.headers.get("X-Requested-With") != "XMLHttpRequest":
        return jsonify({"status": "error", "message": "This request could not be verified."}), 400
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"status": "error", "message": "Submit profile details as JSON."}), 400

    user = g.dashboard_user
    name = payload.get("name")
    email = payload.get("email")
    phone = payload.get("phone")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 50:
        return jsonify({"status": "error", "message": "Enter a name using 1 to 50 characters."}), 400
    if not isinstance(email, str) or len(email.strip()) > 120 or "@" not in email.strip():
        return jsonify({"status": "error", "message": "Enter a valid email address."}), 400
    name = name.strip()
    email = email.strip().casefold()
    phone = phone.strip() if isinstance(phone, str) else ""
    phone = phone or None
    if phone is not None and len(phone) > 20:
        return jsonify({"status": "error", "message": "Phone number must be 20 characters or fewer."}), 400
    if User.query.filter(db.func.lower(User.email) == email, User.id != user.id).first():
        return jsonify({"status": "error", "message": "That email address is already in use."}), 409
    if phone and User.query.filter(User.phone == phone, User.id != user.id).first():
        return jsonify({"status": "error", "message": "That phone number is already in use."}), 409

    email_changed = email != user.email
    phone_changed = phone != user.phone
    user.name = name
    user.email = email
    user.phone = phone
    if user.employee is not None and user.employee.organization_id == user.organization_id:
        user.employee.full_name = name
        user.employee.email = email
        user.employee.phone = phone
    if email_changed:
        user.email_verified = False
    if phone_changed:
        user.phone_verified = False
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"status": "error", "message": "Email or phone number is already in use."}), 409
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Profile update failed for user %s.", user.id)
        return jsonify({"status": "error", "message": "Unable to save your profile changes."}), 500

    session["email"] = user.email
    role_label = "Workspace owner" if is_initial_workspace_owner(user) else "No role assigned"
    if (
        role_label != "Workspace owner"
        and user.employee is not None
        and user.employee.organization_id == user.organization_id
    ):
        role_names = sorted({
            assignment.role.name
            for assignment in user.employee.role_assignments
            if assignment.is_active()
            and assignment.role is not None
            and assignment.role.status == RoleStatus.ACTIVE
            and assignment.role.organization_id in (None, user.organization_id)
        }, key=str.casefold)
        if role_names:
            role_label = ", ".join(role_names)
    return jsonify({
        "status": "success",
        "message": "Profile updated successfully.",
        "data": {"name": user.name, "email": user.email, "phone": user.phone or "", "role": role_label},
    })

@dashboard_bp.route("/dashboard/location")
def dashboard_location():
    # Later you can retrieve the user's organization,
    # saved locations, properties, etc. here.

    return render_template(
        "dashboard/partials/location.html"
    )


@dashboard_bp.route("/dashboard/create/<string:create_type>")
def create_partial(create_type):

    partials = {
    "record": "partials/create_record.html",
    "transaction": "partials/create_transaction.html",
    "task": "partials/create_task.html",
    "contact": "partials/create_contact.html",
    "document": "partials/create_document.html",
    "custom": "partials/create_more.html"
}

    template = partials.get(create_type)

    if not template:
        return "Invalid creation type", 404

    return render_template(template)

@dashboard_bp.route("/dashboard/overview")
def modules_overview():
    """user = User.query.filter_by(email=session["email"]).first()

    if not user:
        return redirect(url_for("home.home"))

    organization = Organization.query.get(user.organization_id)

    # All modules configured by this organization
    modules = (
        Module.query
        .join(Branch, Branch.module_id == Module.id)
        .filter(Branch.organization_id == organization.id)
        .distinct()
        .all()
    )

    module_data = []

    for module in modules:

        branches = Branch.query.filter_by(
            organization_id=organization.id,
            module_id=module.id
        ).all()

        branch_list = []

        for branch in branches:

            employee_count = Employee.query.filter_by(
                organization_id=organization.id,
                module_id=module.id,
                operating_unit_id=branch.id
            ).count()

            manager = Employee.query.filter_by(
                organization_id=organization.id,
                module_id=module.id,
                operating_unit_id=branch.id,
                role="Manager"
            ).first()

            branch_list.append({
                "id": branch.id,
                "name": branch.name,
                "location": branch.address,
                "employees": employee_count,
                "manager": manager.full_name if manager else "-"
            })

        module_data.append({
            "id": module.id,
            "name": module.name,
            "status": "Active",
            "branches": branch_list
        })"""

    return render_template("dashboard/partials/modules_overview.html",
    organization={
        "id":1,
        "name":"Kamande construction Ltd",
        "workspace":"Production Workspace",
        "logo":None
    },

    module_data=[
        {
            "id":1,
            "name":"Property Management",
            "description":"Manage rental properties, tenants and payments.",

            "status":"active",

            "icon":"fa-building",

            "color":"#2563EB",

            "color_bg":"#EFF6FF",

            "branches":[

                {
                    "id":1,

                    "name":"Westlands Apartments",

                    "location":"Westlands, Nairobi",

                    "is_main":True,

                    "manager":"John Mwangi",

                    "icon":"fa-building",

                    "health_status":"healthy",

                    "sync_status":"synced",

                    "payroll_enabled":True,

                    "assets_count":154,

                    "customers_count":146,

                    "today_activity":12,

                    "last_activity":"10 mins ago",

                    "employees":[

                        {
                            "name":"John Mwangi",
                            "role":"Branch Manager",
                            "department":"Management",
                            "avatar_color":"#DBEAFE",
                            "avatar_text_color":"#1D4ED8"
                        },

                        {
                            "name":"Mary Wanjiku",
                            "role":"Accountant",
                            "department":"Finance",
                            "avatar_color":"#DCFCE7",
                            "avatar_text_color":"#15803D"
                        },

                        {
                            "name":"Peter Maina",
                            "role":"Caretaker",
                            "department":"Operations",
                            "avatar_color":"#FEF3C7",
                            "avatar_text_color":"#92400E"
                        },

                        {
                            "name":"Grace Njeri",
                            "role":"Receptionist",
                            "department":"Customer Service",
                            "avatar_color":"#F3E8FF",
                            "avatar_text_color":"#7E22CE"
                        },

                        {
                            "name":"James Kariuki",
                            "role":"Maintenance Officer",
                            "department":"Maintenance",
                            "avatar_color":"#CCFBF1",
                            "avatar_text_color":"#0F766E"
                        }
                    ],

                    "payment_methods":[

                        {
                            "name":"Cash",
                            "icon":"fa-money-bill-wave",
                            "color":"#16A34A",
                            "bg_color":"#DCFCE7",
                            "description":"Cash payments",
                            "is_default":True
                        },

                        {
                            "name":"M-PESA",
                            "icon":"fa-mobile-screen",
                            "color":"#059669",
                            "bg_color":"#D1FAE5",
                            "description":"Safaricom M-PESA",
                            "is_default":False
                        },

                        {
                            "name":"Bank Transfer",
                            "icon":"fa-building-columns",
                            "color":"#2563EB",
                            "bg_color":"#DBEAFE",
                            "description":"Direct bank deposits",
                            "is_default":False
                        }

                    ]
                },

                {
                    "id":2,

                    "name":"Greek Apartments II",

                    "location":"Kilimani",

                    "is_main":False,

                    "manager":"Susan Wairimu",

                    "icon":"fa-city",

                    "health_status":"warning",

                    "sync_status":"pending",

                    "payroll_enabled":True,

                    "assets_count":98,

                    "customers_count":91,

                    "today_activity":7,

                    "last_activity":"35 mins ago",

                    "employees":[

                        {
                            "name":"Susan Wairimu",
                            "role":"Branch Manager",
                            "department":"Management",
                            "avatar_color":"#DBEAFE",
                            "avatar_text_color":"#1D4ED8"
                        },

                        {
                            "name":"Paul Mutiso",
                            "role":"Security Supervisor",
                            "department":"Security",
                            "avatar_color":"#FEE2E2",
                            "avatar_text_color":"#991B1B"
                        },

                        {
                            "name":"Faith Atieno",
                            "role":"Receptionist",
                            "department":"Customer Service",
                            "avatar_color":"#F3E8FF",
                            "avatar_text_color":"#7E22CE"
                        }

                    ],

                    "payment_methods":[

                        {
                            "name":"Cash",

                            "icon":"fa-money-bill-wave",

                            "color":"#16A34A",

                            "bg_color":"#DCFCE7",

                            "description":"Cash payments",

                            "is_default":True
                        },
                        {
                            "name":"M-PESA",

                            "icon":"fa-mobile-screen",

                            "color":"#059669",

                            "bg_color":"#D1FAE5",

                            "description":"Mobile payments",

                            "is_default":False
                        }
                    ]
                }
            ]
        },

        {
            "id":2,

            "name":"Farm Management",

            "description":"Livestock, crops and field operations.",

            "status":"active",

            "icon":"fa-seedling",

            "color":"#16A34A",

            "color_bg":"#F0FDF4",

            "branches":[
                
            ]
        },

        {
            "id":3,

            "name":"Retail & Commerce",

            "description":"Inventory, POS and customer sales.",

            "status":"active",

            "icon":"fa-cart-shopping",

            "color":"#D97706",

            "color_bg":"#FFF7ED",

            "branches":[
                
            ]
        },

        {
                    "id":5,
        
                    "name":"transport",
        
                    "description":"Livestock, crops and field operations.",
        
                    "status":"active",
        
                    "icon":"fa-seedling",
        
                    "color":"#16A34A",
        
                    "color_bg":"#F0FDF4",
        
                    "branches":[
                        
                    ]
                },

    ]
)
