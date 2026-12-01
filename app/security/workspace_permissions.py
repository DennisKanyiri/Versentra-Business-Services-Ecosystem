"""Workspace ownership, role permissions, and resource scopes."""

from datetime import datetime

from flask import g, session

from ..models.core.employee_roles import EmployeeRoleStatus
from ..models.core.modules import Module
from ..models.core.organization_modules import ModuleSubscriptionStatus, OrganizationModule
from ..models.core.permission_overrides import PermissionOverrideEffect
from ..models.core.permissions import Permission
from ..models.core.roles import RoleStatus
from ..models.core.users import AccountStatus, User
from ..models.core.workspace_subscription import WorkspaceSubscription
from ..services.workspace_billing_access import module_access_is_current

WORKSPACE_RBAC_ENABLED = True
_ENABLED_MODULE_STATUSES = {
    ModuleSubscriptionStatus.ACTIVE,
    ModuleSubscriptionStatus.TRIAL,
}


def current_workspace_user():
    """Resolve the active account from the existing signed-in session."""
    email = session.get("email")
    if not email:
        return None

    cache = getattr(g, "_workspace_user_cache", None)
    if cache is None:
        cache = g._workspace_user_cache = {}
    if email not in cache:
        user = User.query.filter_by(email=email).first()
        cache[email] = (
            user
            if user
            and user.organization_id
            and user.account_status == AccountStatus.ACTIVE
            else None
        )
    return cache[email]


def is_initial_workspace_owner(user):
    """The first registered account is the protected workspace root."""
    if not user or not user.organization_id:
        return False

    cache = getattr(g, "_workspace_owner_cache", None)
    if cache is None:
        cache = g._workspace_owner_cache = {}
    organization_id = user.organization_id
    if organization_id not in cache:
        first_user_id = (
            User.query.filter_by(organization_id=organization_id)
            .order_by(User.id.asc())
            .with_entities(User.id)
            .first()
        )
        cache[organization_id] = first_user_id[0] if first_user_id else None
    return cache[organization_id] == user.id


def is_workspace_owner(user):
    """Compatibility alias for callers using the original helper name."""
    return is_initial_workspace_owner(user)


def workspace_access_level(user):
    if not user or not user.organization_id:
        return "none"
    return "initial_owner" if is_initial_workspace_owner(user) else "member"


def account_accessible_module_ids(user, module_ids):
    """Return modules represented by the member's granted module permissions."""
    if not user or not user.organization_id:
        return []
    try:
        allowed_ids = {int(module_id) for module_id in module_ids}
    except (TypeError, ValueError):
        return []
    if not allowed_ids:
        return []
    if is_initial_workspace_owner(user):
        return sorted(allowed_ids)

    permission_codes = set(workspace_permission_codes(user))
    if not permission_codes:
        return []
    modules = Module.query.filter(Module.id.in_(allowed_ids)).order_by(Module.id).all()
    return [
        module.id
        for module in modules
        if any(permission.code in permission_codes for permission in module.permissions)
    ]


def single_account_module_id(user, module_ids):
    """Choose one stable business domain for a non-owner account view.

    Callers supply only module IDs already authorized for the specific page or
    utility. Prefer the employee's primary branch or explicit role/scope
    assignment, then fall back to the lowest permitted module ID.
    """
    if not user or not user.organization_id:
        return None
    try:
        allowed_ids = {int(module_id) for module_id in module_ids}
    except (TypeError, ValueError):
        return None
    if not allowed_ids:
        return None

    employee = user.employee
    if (
        employee is None
        or employee.organization_id != user.organization_id
        or employee.user_id != user.id
    ):
        return min(allowed_ids)

    branch = employee.branch
    if (
        branch is not None
        and branch.organization_id == user.organization_id
        and branch.module_id in allowed_ids
    ):
        return branch.module_id

    assignments = sorted(
        employee.role_assignments,
        key=lambda assignment: assignment.id or 0,
    )
    for assignment in assignments:
        role = assignment.role
        if (
            assignment.organization_id != user.organization_id
            or assignment.employee_id != employee.id
            or assignment.status != EmployeeRoleStatus.ACTIVE
            or not assignment.is_active()
            or role is None
            or role.status != RoleStatus.ACTIVE
            or role.organization_id not in (None, user.organization_id)
        ):
            continue

        if role.module_id in allowed_ids:
            return role.module_id

        scoped_ids = sorted({
            scope.module_id
            for scope in assignment.scopes
            if scope.organization_id == user.organization_id
            and scope.employee_role_id == assignment.id
            and scope.is_active()
            and scope.module_id in allowed_ids
        })
        if scoped_ids:
            return scoped_ids[0]

        permission_module_ids = sorted({
            permission.module_id
            for permission in role.permissions
            if permission.module_id in allowed_ids
        })
        if permission_module_ids:
            return permission_module_ids[0]

        override_module_ids = sorted({
            override.permission.module_id
            for override in assignment.permission_overrides
            if override.is_active()
            and override.effect == PermissionOverrideEffect.GRANT
            and override.organization_id == user.organization_id
            and override.permission is not None
            and override.permission.module_id in allowed_ids
        })
        if override_module_ids:
            return override_module_ids[0]

    return min(allowed_ids)


def _module_is_enabled(user, module_id):
    if module_id is None:
        return True
    module = Module.query.filter_by(id=module_id).first()
    if module is None:
        return False
    enrollment = OrganizationModule.query.filter(
        OrganizationModule.organization_id == user.organization_id,
        OrganizationModule.module_id == module.id,
        OrganizationModule.status.in_(_ENABLED_MODULE_STATUSES),
    ).first()
    enrollment_enabled = bool(
        enrollment
        and (enrollment.expires_at is None or enrollment.expires_at > datetime.utcnow())
    )
    if not enrollment_enabled:
        return False

    cache = getattr(g, "_workspace_billing_states", None)
    if cache is None:
        cache = g._workspace_billing_states = {}
    if user.organization_id not in cache:
        record = WorkspaceSubscription.query.filter_by(
            organization_id=user.organization_id
        ).first()
        cache[user.organization_id] = record.configuration if record else None
    return module_access_is_current(
        cache[user.organization_id],
        module_id,
        configured_module_ids=[module_id],
    )


def _normalized_scope_type(value):
    return (value or "").strip().casefold().replace("-", "_").replace(" ", "_")


def _scope_matches(scope, module_id, resource_type, resource_id):
    if not scope.is_active() or scope.organization_id != scope.employee_role.organization_id:
        return False
    if scope.module_id not in (None, module_id):
        return False

    scope_type = _normalized_scope_type(scope.scope_type)
    target_type = _normalized_scope_type(resource_type)
    if scope.scope_id is None:
        if scope_type in {"organization", "org"}:
            return True
        return (
            module_id is not None
            and scope.module_id == module_id
            and (
                scope_type in {"module", "domain"}
                or not target_type
                or scope_type == target_type
            )
        )

    if resource_id is None:
        return False
    try:
        return (
            int(scope.scope_id) == int(resource_id)
            and (not target_type or scope_type == target_type)
        )
    except (TypeError, ValueError):
        return str(scope.scope_id) == str(resource_id) and (
            not target_type or scope_type == target_type
        )


def _assignment_grants(assignment, permission, module_id, resource_type, resource_id):
    role = assignment.role
    if role is None or role.status != RoleStatus.ACTIVE:
        return False
    if role.organization_id not in (None, assignment.organization_id):
        return False
    if role.module_id is not None and role.module_id != module_id:
        return False

    scopes = [
        scope for scope in assignment.scopes
        if scope.organization_id == assignment.organization_id
        and scope.employee_role_id == assignment.id
        and _scope_matches(scope, module_id, resource_type, resource_id)
    ]
    if role.module_id is not None and not scopes:
        return False
    if role.module_id is None and assignment.scopes and not scopes:
        return False

    baseline = any(item.id == permission.id for item in role.permissions)
    overrides = [
        override for override in assignment.permission_overrides
        if override.organization_id == assignment.organization_id
        and override.permission_id == permission.id
        and override.is_active()
    ]
    matching_scope_ids = {scope.id for scope in scopes}
    scoped_overrides = [
        item for item in overrides
        if item.role_scope_id in matching_scope_ids
    ]
    if any(item.effect == PermissionOverrideEffect.DENY for item in scoped_overrides):
        return False
    if any(item.effect == PermissionOverrideEffect.GRANT for item in scoped_overrides):
        return True

    global_overrides = [item for item in overrides if item.role_scope_id is None]
    if any(item.effect == PermissionOverrideEffect.DENY for item in global_overrides):
        return False
    if any(item.effect == PermissionOverrideEffect.GRANT for item in global_overrides):
        return True
    return baseline


def has_workspace_permission(
    user,
    permission_code,
    *,
    module_id=None,
    resource_type=None,
    resource_id=None,
):
    """Check an active account's permission, assignment, module, and scope.

    A missing resource target means organization/module-wide access is
    required. Resource-scoped assignments are evaluated only when the caller
    supplies the resource being accessed.
    """
    if not user or not user.organization_id:
        return False
    if user.account_status != AccountStatus.ACTIVE:
        return False

    permission = Permission.query.filter_by(code=permission_code).first()
    if permission is None:
        return False
    if module_id is None:
        module_id = permission.module_id
    if permission.module_id is not None and module_id != permission.module_id:
        return False
    if module_id is not None and not _module_is_enabled(user, module_id):
        return False

    if is_initial_workspace_owner(user):
        return True
    if not WORKSPACE_RBAC_ENABLED:
        return True

    employee = user.employee
    if employee is None or employee.organization_id != user.organization_id or employee.user_id != user.id:
        return False

    assignments = employee.role_assignments
    for assignment in assignments:
        if (
            assignment.organization_id != user.organization_id
            or assignment.employee_id != employee.id
            or assignment.employee.organization_id != user.organization_id
            or assignment.status != EmployeeRoleStatus.ACTIVE
            or not assignment.is_active()
        ):
            continue
        if _assignment_grants(
            assignment, permission, module_id, resource_type, resource_id
        ):
            return True
    return False


def has_any_workspace_permission(user, permission_codes, **scope):
    return any(
        has_workspace_permission(user, code, **scope)
        for code in permission_codes
    )


def accessible_resource_ids(user, permission_code, module_id, resource_type):
    """Return authorized resource IDs, or None when access is unscoped."""
    if not user or not user.organization_id:
        return set()
    if user.account_status != AccountStatus.ACTIVE:
        return set()
    permission = Permission.query.filter_by(code=permission_code).first()
    if permission is None or permission.module_id not in (None, module_id):
        return set()
    if module_id is not None and not _module_is_enabled(user, module_id):
        return set()
    if is_initial_workspace_owner(user) or not WORKSPACE_RBAC_ENABLED:
        return None

    employee = user.employee
    if (
        employee is None
        or employee.organization_id != user.organization_id
        or employee.user_id != user.id
    ):
        return set()

    if has_workspace_permission(user, permission_code, module_id=module_id):
        return None

    candidates = set()
    for assignment in employee.role_assignments:
        if (
            assignment.organization_id != user.organization_id
            or assignment.employee_id != employee.id
            or assignment.status != EmployeeRoleStatus.ACTIVE
            or not assignment.is_active()
            or assignment.role is None
            or assignment.role.status != RoleStatus.ACTIVE
            or assignment.role.organization_id not in (None, user.organization_id)
            or assignment.role.module_id not in (None, module_id)
        ):
            continue
        for scope in assignment.scopes:
            if (
                scope.organization_id == user.organization_id
                and scope.employee_role_id == assignment.id
                and scope.scope_id is not None
                and _normalized_scope_type(scope.scope_type)
                == _normalized_scope_type(resource_type)
            ):
                candidates.add(scope.scope_id)
        for override in assignment.permission_overrides:
            scope = override.role_scope
            if (
                override.organization_id == user.organization_id
                and override.employee_role_id == assignment.id
                and override.permission_id == permission.id
                and override.role_scope_id is not None
                and override.is_active()
                and scope is not None
                and scope.scope_id is not None
                and _normalized_scope_type(scope.scope_type)
                == _normalized_scope_type(resource_type)
            ):
                candidates.add(scope.scope_id)

    return {
        resource_id
        for resource_id in candidates
        if has_workspace_permission(
            user,
            permission_code,
            module_id=module_id,
            resource_type=resource_type,
            resource_id=resource_id,
        )
    }


def workspace_permission_codes(user):
    """Return permissions the signed-in user can exercise in any active scope."""
    cache = getattr(g, "_workspace_permission_codes_cache", None)
    if cache is None:
        cache = g._workspace_permission_codes_cache = {}
    if user is None or user.account_status != AccountStatus.ACTIVE:
        return []
    if user.id in cache:
        return cache[user.id]

    permissions = Permission.query.order_by(Permission.code).all()
    if is_initial_workspace_owner(user):
        codes = [
            permission.code
            for permission in permissions
            if permission.module_id is None or _module_is_enabled(user, permission.module_id)
        ]
        cache[user.id] = codes
        return codes

    employee = user.employee
    if employee is None or employee.organization_id != user.organization_id:
        cache[user.id] = []
        return []

    active_scopes = [
        scope
        for assignment in employee.role_assignments
        if assignment.organization_id == user.organization_id
        and assignment.status == EmployeeRoleStatus.ACTIVE
        and assignment.is_active()
        and assignment.role is not None
        and assignment.role.status == RoleStatus.ACTIVE
        and assignment.role.organization_id in (None, user.organization_id)
        for scope in assignment.scopes
        if scope.organization_id == user.organization_id and scope.is_active()
    ]
    codes = []
    for permission in permissions:
        if has_workspace_permission(user, permission.code):
            codes.append(permission.code)
            continue
        for scope in active_scopes:
            if has_workspace_permission(
                user,
                permission.code,
                module_id=scope.module_id,
                resource_type=scope.scope_type,
                resource_id=scope.scope_id,
            ):
                codes.append(permission.code)
                break
    cache[user.id] = codes
    return codes


def workspace_permission_codes_for_module(user, module_id):
    """Return the signed-in account's permissions within one business module."""
    codes = set(workspace_permission_codes(user))
    if not user or not user.organization_id or not module_id:
        return set()
    if is_initial_workspace_owner(user):
        return codes

    employee = user.employee
    if employee is None or employee.organization_id != user.organization_id:
        return set()
    active_assignments = [
        assignment
        for assignment in employee.role_assignments
        if assignment.organization_id == user.organization_id
        and assignment.employee_id == employee.id
        and assignment.status == EmployeeRoleStatus.ACTIVE
        and assignment.is_active()
        and assignment.role is not None
        and assignment.role.status == RoleStatus.ACTIVE
        and assignment.role.organization_id in (None, user.organization_id)
    ]

    scoped_codes = set()
    for code in codes:
        if has_workspace_permission(user, code, module_id=module_id):
            scoped_codes.add(code)
            continue
        for assignment in active_assignments:
            if assignment.role.module_id not in (None, module_id):
                continue
            if any(
                scope.organization_id == user.organization_id
                and scope.employee_role_id == assignment.id
                and scope.module_id in (None, module_id)
                and scope.is_active()
                and has_workspace_permission(
                    user,
                    code,
                    module_id=module_id,
                    resource_type=scope.scope_type,
                    resource_id=scope.scope_id,
                )
                for scope in assignment.scopes
            ):
                scoped_codes.add(code)
                break
    return scoped_codes
