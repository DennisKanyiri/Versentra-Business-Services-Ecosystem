"""Workspace-owner controls for enabled business modules."""

from datetime import datetime

from flask import Blueprint, current_app, g, jsonify, render_template, request, session
from sqlalchemy.exc import SQLAlchemyError

from ..models import (
    Branch,
    BusinessConnection,
    ConstructionMaterial,
    ConstructionProcurementRecord,
    ConstructionRecord,
    ConstructionResourceTransaction,
    ConstructionSite,
    Employee,
    EmployeeRole,
    MobileConversation,
    MobileMessage,
    MobilePayment,
    MobileQrNonce,
    MobileUserConversation,
    MobileUserMessage,
    Module,
    Organization,
    OrganizationModule,
    PermissionOverride,
    Property,
    PropertyBuilding,
    PropertyExpense,
    PropertyLease,
    PropertyLeasePolicySnapshot,
    PropertyMaintenance,
    PropertyPolicy,
    PropertyRentPayment,
    PropertyUnit,
    PropertyUtility,
    RetailActivity,
    RetailBranchProfile,
    RetailCustomer,
    RetailCustomerBranch,
    RetailProduct,
    RetailSale,
    RetailSaleItem,
    RetailStockMovement,
    Role,
    RoleScope,
    Tenant,
    User,
    UserPreference,
    WorkspaceNotification,
    db,
)
from ..models.core.modules import ModuleStatus
from ..models.core.organization_modules import (
    ModuleConfigurationStatus,
    ModuleSubscriptionStatus,
)
from ..models.core.organizations import ManagementScope
from ..models.core.role_permissions import role_permissions
from ..models.modules.construction.projects import ConstructionActivityState
from ..security.workspace_permissions import is_initial_workspace_owner
from ..services.workspace_billing_access import (
    module_access_is_current,
    module_access_until,
    workspace_access_is_current,
)
from .billing import (
    MODULE_MONTHLY_SURCHARGE,
    expire_billing_state,
    get_workspace_billing_state,
    parse_billing_datetime,
    sync_workspace_module_billing_state,
)


workspace_modules_bp = Blueprint(
    "workspace_modules", __name__, url_prefix="/dashboard/modules"
)

_ENABLED_STATUSES = {
    ModuleSubscriptionStatus.ACTIVE,
    ModuleSubscriptionStatus.TRIAL,
}

_MODULE_ICONS = {
    "Property Management": "fa-building",
    "Retail & Commerce": "fa-store",
    "Construction": "fa-helmet-safety",
    "Hospitality": "fa-hotel",
    "Agriculture": "fa-seedling",
    "Manufacturing": "fa-industry",
    "Warehousing": "fa-warehouse",
    "Fleet & Transport": "fa-truck",
    "Healthcare": "fa-heart-pulse",
    "Education": "fa-graduation-cap",
    "Equipment & Assets": "fa-screwdriver-wrench",
    "Projects & Contracts": "fa-diagram-project",
}


@workspace_modules_bp.before_request
def require_workspace_owner():
    if request.endpoint == "workspace_modules.static":
        return None
    email = session.get("email")
    user = User.query.filter_by(email=email).first() if email else None
    if not user or not user.organization_id:
        return jsonify({"status": "error", "message": "Authentication is required."}), 401
    if not is_initial_workspace_owner(user):
        return jsonify({"status": "error", "message": "Only the initial workspace owner can manage modules."}), 403
    g.workspace_module_user = user


def _enrollment_is_enabled(enrollment, now):
    return bool(
        enrollment
        and enrollment.status in _ENABLED_STATUSES
        and (enrollment.expires_at is None or enrollment.expires_at > now)
    )


def _module_catalog(organization_id):
    now = datetime.utcnow()
    billing_state = get_workspace_billing_state(organization_id)
    enrollments = {
        row.module_id: row
        for row in OrganizationModule.query.filter_by(
            organization_id=organization_id
        ).all()
    }
    configured_module_ids = list(enrollments)
    catalog = []
    for module in Module.query.order_by(Module.name.asc()).all():
        enrollment = enrollments.get(module.id)
        enabled = (
            module.status == ModuleStatus.ACTIVE
            and enrollment is not None
            and enrollment.status in _ENABLED_STATUSES
        )
        paid_until = module_access_until(
            billing_state, module.id, configured_module_ids
        )
        paid = bool(paid_until and paid_until > now)
        accessible = bool(
            enabled
            and paid
            and workspace_access_is_current(billing_state, now)
            and module_access_is_current(
                billing_state, module.id, now, configured_module_ids
            )
        )
        catalog.append({
            "id": module.id,
            "name": module.name,
            "description": module.description or "",
            "icon": _MODULE_ICONS.get(module.name, "fa-cubes"),
            "available": module.status == ModuleStatus.ACTIVE,
            "platform_status": module.status.value,
            "enabled": enabled,
            "configured": enrollment is not None,
            "suspended": bool(
                enrollment
                and enrollment.status == ModuleSubscriptionStatus.SUSPENDED
            ),
            "paid": paid,
            "accessible": accessible,
            "payment_required": bool(enabled and not accessible),
            "paid_through": paid_until.isoformat() if paid_until else None,
            "enrollment_status": enrollment.status.value if enrollment else None,
            "configuration_status": (
                enrollment.configuration_status.value if enrollment else None
            ),
            "expires_at": enrollment.expires_at.isoformat() if enrollment and enrollment.expires_at else None,
        })
    return catalog


def _active_enrollments(organization_id):
    now = datetime.utcnow()
    return [
        row
        for row in OrganizationModule.query.filter_by(
            organization_id=organization_id
        ).all()
        if row.status in _ENABLED_STATUSES
        and row.module
        and row.module.status == ModuleStatus.ACTIVE
    ]


def _sync_dashboard_scope(organization):
    enabled = _active_enrollments(organization.id)
    if len(enabled) == 1:
        organization.management_scope = ManagementScope.SINGLE_DOMAIN
    else:
        organization.management_scope = ManagementScope.MULTI_DOMAIN
    return len(enabled)


def _current_access_window(organization_id):
    state = get_workspace_billing_state(organization_id)
    if not state:
        return ModuleSubscriptionStatus.TRIAL, None, False
    if expire_billing_state(state):
        return None, None, True
    paid_through = state.get("paid_through")
    if paid_through:
        return ModuleSubscriptionStatus.ACTIVE, parse_billing_datetime(paid_through), False
    trial_ends_at = state.get("trial_ends_at")
    return (
        ModuleSubscriptionStatus.TRIAL,
        parse_billing_datetime(trial_ends_at) if trial_ends_at else None,
        False,
    )


def _delete_property_module_data(organization_id):
    property_ids = [
        row[0] for row in db.session.query(Property.id).filter_by(
            organization_id=organization_id
        ).all()
    ]
    lease_ids = [
        row[0] for row in db.session.query(PropertyLease.id).filter(
            PropertyLease.property_id.in_(property_ids)
        ).all()
    ] if property_ids else []

    if lease_ids:
        PropertyRentPayment.query.filter(PropertyRentPayment.lease_id.in_(lease_ids)).delete(synchronize_session=False)
        PropertyLeasePolicySnapshot.query.filter(
            PropertyLeasePolicySnapshot.lease_id.in_(lease_ids)
        ).delete(synchronize_session=False)
        PropertyLease.query.filter(PropertyLease.id.in_(lease_ids)).delete(synchronize_session=False)
    if property_ids:
        PropertyMaintenance.query.filter(PropertyMaintenance.property_id.in_(property_ids)).delete(synchronize_session=False)
        PropertyExpense.query.filter(PropertyExpense.property_id.in_(property_ids)).delete(synchronize_session=False)
        PropertyUtility.query.filter(PropertyUtility.property_id.in_(property_ids)).delete(synchronize_session=False)
        PropertyPolicy.query.filter(PropertyPolicy.property_id.in_(property_ids)).delete(synchronize_session=False)
        PropertyUnit.query.filter(PropertyUnit.property_id.in_(property_ids)).delete(synchronize_session=False)
        PropertyBuilding.query.filter(PropertyBuilding.property_id.in_(property_ids)).delete(synchronize_session=False)
        Property.query.filter(Property.id.in_(property_ids)).delete(synchronize_session=False)


def _delete_retail_module_data(organization_id):
    RetailSaleItem.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    RetailStockMovement.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    RetailCustomerBranch.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    RetailActivity.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    RetailSale.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    RetailProduct.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    RetailCustomer.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)


def _delete_construction_module_data(organization_id):
    ConstructionRecord.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    ConstructionProcurementRecord.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    ConstructionResourceTransaction.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    ConstructionActivityState.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    ConstructionSite.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)
    ConstructionMaterial.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)


def _permanently_delete_module_data(organization_id, module):
    branches = Branch.query.filter_by(
        organization_id=organization_id,
        module_id=module.id,
    ).all()
    branch_ids = [branch.id for branch in branches]

    if module.name == "Property Management":
        _delete_property_module_data(organization_id)
    elif module.name == "Retail & Commerce":
        _delete_retail_module_data(organization_id)
    elif module.name == "Construction":
        _delete_construction_module_data(organization_id)

    connection_ids = [
        row[0] for row in db.session.query(BusinessConnection.id).filter_by(
            organization_id=organization_id,
            module_id=module.id,
        ).all()
    ]
    conversation_ids = [
        row[0] for row in db.session.query(MobileConversation.id).filter(
            MobileConversation.business_connection_id.in_(connection_ids)
        ).all()
    ] if connection_ids else []
    mobile_customer_conversation_ids = [
        row[0] for row in db.session.query(MobileUserConversation.id).filter(
            MobileUserConversation.business_connection_id.in_(connection_ids)
        ).all()
    ] if connection_ids else []
    nonce_ids = [
        row[0] for row in db.session.query(MobileQrNonce.id).filter_by(
            organization_id=organization_id,
            module_id=module.id,
        ).all()
    ]
    if conversation_ids:
        MobileMessage.query.filter(
            MobileMessage.conversation_id.in_(conversation_ids)
        ).delete(synchronize_session=False)
        MobileConversation.query.filter(
            MobileConversation.id.in_(conversation_ids)
        ).delete(synchronize_session=False)
    if mobile_customer_conversation_ids:
        MobileUserMessage.query.filter(
            MobileUserMessage.conversation_id.in_(mobile_customer_conversation_ids)
        ).delete(synchronize_session=False)
        MobileUserConversation.query.filter(
            MobileUserConversation.id.in_(mobile_customer_conversation_ids)
        ).delete(synchronize_session=False)
    if nonce_ids:
        MobilePayment.query.filter(
            MobilePayment.qr_nonce_id.in_(nonce_ids)
        ).delete(synchronize_session=False)
        MobileQrNonce.query.filter(MobileQrNonce.id.in_(nonce_ids)).delete(synchronize_session=False)
    if connection_ids:
        BusinessConnection.query.filter(
            BusinessConnection.id.in_(connection_ids)
        ).delete(synchronize_session=False)

    if module.name == "Property Management":
        Tenant.query.filter_by(organization_id=organization_id).delete(synchronize_session=False)

    if branch_ids:
        Employee.query.filter(Employee.branch_id.in_(branch_ids)).update(
            {Employee.branch_id: None},
            synchronize_session=False,
        )
        RetailBranchProfile.query.filter(
            RetailBranchProfile.branch_id.in_(branch_ids)
        ).delete(synchronize_session=False)
        Branch.query.filter(Branch.id.in_(branch_ids)).delete(synchronize_session=False)

    role_ids = [
        row[0] for row in db.session.query(Role.id).filter_by(
            organization_id=organization_id,
            module_id=module.id,
        ).all()
    ]
    if role_ids:
        assignment_ids = [
            row[0] for row in db.session.query(EmployeeRole.id).filter(
                EmployeeRole.organization_id == organization_id,
                EmployeeRole.role_id.in_(role_ids),
            ).all()
        ]
        if assignment_ids:
            RoleScope.query.filter(
                RoleScope.employee_role_id.in_(assignment_ids)
            ).delete(synchronize_session=False)
            PermissionOverride.query.filter(
                PermissionOverride.employee_role_id.in_(assignment_ids)
            ).delete(synchronize_session=False)
            EmployeeRole.query.filter(
                EmployeeRole.id.in_(assignment_ids)
            ).delete(synchronize_session=False)
        db.session.execute(
            role_permissions.delete().where(role_permissions.c.role_id.in_(role_ids))
        )
        Role.query.filter(Role.id.in_(role_ids)).delete(synchronize_session=False)

    user_ids = [
        row[0] for row in db.session.query(User.id).filter_by(
            organization_id=organization_id
        ).all()
    ]
    if user_ids:
        UserPreference.query.filter(
            UserPreference.user_id.in_(user_ids),
            UserPreference.dashboard_module_id == module.id,
        ).update(
            {UserPreference.dashboard_module_id: None},
            synchronize_session=False,
        )


@workspace_modules_bp.get("/manage")
def manage_workspace_modules():
    return render_template(
        "dashboard/partials/modules_management.html",
        modules=_module_catalog(g.workspace_module_user.organization_id),
        workspace_owner=True,
        module_monthly_price=MODULE_MONTHLY_SURCHARGE,
    )


@workspace_modules_bp.get("/api")
def workspace_modules_api():
    return jsonify({
        "status": "success",
        "data": _module_catalog(g.workspace_module_user.organization_id),
    })


@workspace_modules_bp.post("/api/<int:module_id>")
def update_workspace_module(module_id):
    user = g.workspace_module_user
    organization = Organization.query.filter_by(id=user.organization_id).first()
    payload = request.get_json(silent=True)
    if not organization:
        return jsonify({"status": "error", "message": "The workspace could not be found."}), 404
    if not isinstance(payload, dict):
        return jsonify({"status": "error", "message": "Submit a module action as JSON."}), 400

    try:
        module = Module.query.filter_by(id=module_id).first()
        if module is None:
            return jsonify({"status": "error", "message": "The selected module could not be found."}), 404

        action = payload.get("action")
        enrollment = OrganizationModule.query.filter_by(
            organization_id=organization.id,
            module_id=module.id,
        ).first()
        if action == "disable":
            action = "suspend"
        elif action == "enable":
            action = "unsuspend" if enrollment else "add"

        enabled_before = _enrollment_is_enabled(enrollment, datetime.utcnow())

        if action in {"add", "unsuspend"}:
            if module.status != ModuleStatus.ACTIVE:
                return jsonify({"status": "error", "message": "This module is not available in the current release."}), 409
            if enrollment is not None and enabled_before:
                return jsonify({"status": "error", "message": "{} is already enabled.".format(module.name)}), 409
            if action == "add" and enrollment is not None:
                return jsonify({"status": "error", "message": "Use the enable action to reactivate this module."}), 409
            if action == "unsuspend" and enrollment is None:
                return jsonify({"status": "error", "message": "{} has not been added to this workspace.".format(module.name)}), 409
            if action == "add":
                enrollment = OrganizationModule(
                    organization_id=organization.id,
                    module_id=module.id,
                )
                db.session.add(enrollment)
            access_status, access_end, expired = _current_access_window(organization.id)
            enrollment.status = (
                ModuleSubscriptionStatus.TRIAL
                if expired
                else access_status or ModuleSubscriptionStatus.TRIAL
            )
            enrollment.expires_at = None if expired else access_end
            if action == "add":
                enrollment.configuration_status = ModuleConfigurationStatus.CONFIGURED
            enrollment.settings = {
                **(enrollment.settings or {}),
                "workspace_disabled": False,
            }
            billing_state = get_workspace_billing_state(organization.id)
            if billing_state and not expired:
                paid_until = module_access_until(
                    billing_state,
                    module.id,
                    configured_module_ids=[
                        row[0] for row in db.session.query(
                            OrganizationModule.module_id
                        ).filter_by(organization_id=organization.id).all()
                    ],
                )
                if paid_until and paid_until > datetime.utcnow():
                    enrollment.expires_at = paid_until
            if billing_state and billing_state.get("payment_status") == "trial":
                message = "{} {} for the active trial.".format(
                    module.name, "added" if action == "add" else "enabled"
                )
            else:
                message = "{} {}; confirm its module charge in Workspace Billing before use.".format(
                    module.name, "added" if action == "add" else "enabled"
                )
        elif action == "suspend":
            if enrollment is None or not enabled_before:
                return jsonify({"status": "error", "message": "{} is not currently enabled.".format(module.name)}), 409
            enrollment.status = ModuleSubscriptionStatus.SUSPENDED
            enrollment.settings = {
                **(enrollment.settings or {}),
                "workspace_disabled": True,
            }
            message = "{} suspended; its records are preserved.".format(module.name)
        elif action == "delete":
            if enrollment is None:
                return jsonify({"status": "error", "message": "{} is not enrolled in this workspace.".format(module.name)}), 409
            if payload.get("confirm_module_name") != module.name:
                return jsonify({"status": "error", "message": "Confirm the exact module name before permanently removing it."}), 400
            _permanently_delete_module_data(organization.id, module)
            db.session.delete(enrollment)
            message = "{} and its records were permanently removed.".format(module.name)
        else:
            return jsonify({"status": "error", "message": "Choose a valid module action."}), 400

        previous_scope = organization.management_scope
        enabled_count = _sync_dashboard_scope(organization)
        db.session.flush()
        if organization.management_scope != previous_scope:
            owner_preference = UserPreference.query.filter_by(
                user_id=user.id
            ).first()
            if owner_preference:
                owner_preference.dashboard_view = organization.management_scope.value
                owner_preference.dashboard_module_id = (
                    _active_enrollments(organization.id)[0].module_id
                    if organization.management_scope == ManagementScope.SINGLE_DOMAIN
                    else None
                )
        sync_workspace_module_billing_state(organization.id)
        db.session.add(WorkspaceNotification(
            organization_id=organization.id,
            actor_user_id=user.id,
            event_type="workspace.modules_changed",
            message="Workspace modules updated by {}: {}.".format(
                user.name,
                message,
            ),
            details={
                "module_id": module.id,
                "module_name": module.name,
                "action": action,
                "enabled_module_count": enabled_count,
                "management_scope": organization.management_scope.value,
            },
        ))
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Workspace module action failed.")
        return jsonify({"status": "error", "message": "Unable to update the workspace module."}), 500

    return jsonify({
        "status": "success",
        "message": message,
        "data": {
            "modules": _module_catalog(organization.id),
            "management_scope": organization.management_scope.value,
            "enabled_module_count": enabled_count,
        },
    })
