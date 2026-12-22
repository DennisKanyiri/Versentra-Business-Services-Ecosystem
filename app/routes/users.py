"""
UOMS — Users Management Blueprint (login accounts + RBAC) — v2

This revision aligns the in-memory stand-in models with the REAL SQLAlchemy
schema you supplied (User, Role, Permission, EmployeeRole, RoleScope,
PermissionOverride, role_permissions association table). Field names below
match those models 1:1 wherever a field is used, so migrating later is a
mechanical swap of the DATA ACCESS LAYER functions for ORM queries — same
approach as v1, just now shaped against your real tables instead of a
guessed shape.

KEY SCHEMA FACTS THIS REVISION NOW RESPECTS (previously simplified away):

  - EmployeeRole has a UNIQUE (organization_id, employee_id, role_id)
    constraint. A role is assigned to an employee ONCE. Multiple branches/
    scopes for that same role are multiple RoleScope ROWS hanging off the
    SAME EmployeeRole — never multiple EmployeeRole rows for the same role.
    See find_or_create_employee_role().

  - RoleScope.scope_type is a free-text resource-type slug ("branch",
    "property", "site", "facility", ...), not a boolean. Each module in
    MODULES below declares its own resource_type so the slug used is
    correct per module (spec: "scope_type and scope_id are polymorphic
    because different UOMS modules own different resource tables").

  - PermissionOverride attaches to an employee_role_id and OPTIONALLY to a
    role_scope_id. role_scope_id = NULL means the override applies
    globally to that employee's role assignment, in every scope. A set
    role_scope_id means the override applies ONLY within that one branch/
    resource. This is exactly the mechanism the new frontend's per-role
    "permission override" dialog needs, opened from a specific place in
    the System / Module / Branch tree.

  - Effective-permission precedence, per the PermissionOverride docstring,
    implemented in get_effective_permissions_for_context():
        1. Scope-specific DENY
        2. Scope-specific GRANT
        3. Global DENY   (role_scope_id is NULL)
        4. Global GRANT  (role_scope_id is NULL)
        5. Role-derived permission (inherited baseline)

FRONTEND UX THIS BACKEND SUPPORTS (the actual ask of this revision):

  Set User Access
    -> choose access type (general / rbac / custom)
    -> choose SCOPE FIRST, before any role list is shown:
         - whole organization, or
         - specific scope -> a modal listing modules (all 4, or — for an
           EXISTING employee — only the modules they already operate in,
           see GET /access/<employee_id>/modules-in-use), each expandable
           to pick specific branch(es) (GET /scopes/<module_id>)
    -> THEN an accordion/tree: System (always, org-wide) at top, then one
       entry per module in scope, each expanding to its branch(es) (or
       straight to roles if scope is whole-organization/whole-module),
       each expanding to that module's roles as checkboxes
    -> clicking a role (not its checkbox) opens a permission-override
       dialog: the role's baseline permissions pre-checked, every other
       permission in that role's scope (system or module) listed
       unchecked, admin free to add/remove -> diffed into PermissionOverride
       grant/deny rows scoped to wherever in the tree the role was clicked

See GET /access/<employee_id> (returns both a flat "summary" for simple
display and a "tree_state" shaped for rehydrating this exact tree editor),
POST /access/<employee_id>/role-context, POST .../role-context/remove, and
POST .../overrides.

Employee and login-account records are persisted. User creation applies
the selected role assignments, scopes, and permission overrides atomically.
"""

from flask import Blueprint, current_app, jsonify, request, render_template, session
from datetime import datetime, date
from functools import wraps
from itertools import count
import re
import uuid
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.security import generate_password_hash

from .. import db
from ..models.core.users import AccountStatus, User as CoreUser
from ..models.core.employees import Employee as CoreEmployee
from ..models.core.employee_roles import EmployeeRole as CoreEmployeeRole, EmployeeRoleStatus
from ..models.core.permission_overrides import PermissionOverride as CorePermissionOverride, PermissionOverrideEffect
from ..models.core.permissions import Permission as CorePermission
from ..models.core.role_scopes import RoleScope as CoreRoleScope
from ..models.core.roles import Role as CoreRole, RoleStatus
from ..security.workspace_permissions import has_workspace_permission, workspace_access_level

users_bp = Blueprint("users", __name__, url_prefix="/users")

TODAY = date(2026, 8, 24)

# ---------------------------------------------------------------------------
# ID COUNTERS — the real schema uses db.Integer primary keys; mirror that
# instead of uuid hex strings for the models that are actual Integer PKs.
# ---------------------------------------------------------------------------

_employee_role_id_counter = count(1)
_role_scope_id_counter = count(1)
_permission_override_id_counter = count(1)
_permission_id_counter = count(1)
_role_id_counter = count(1)


# ---------------------------------------------------------------------------
# Workspace account authorization
# ---------------------------------------------------------------------------

def _signed_in_user():
    email = session.get("email")
    return CoreUser.query.filter_by(email=email).first() if email else None


def current_user_has_permission(code):
    return has_workspace_permission(_signed_in_user(), code)


def require_permission(code):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user_has_permission(code):
                return error(f"You do not have permission to perform this action ({code}).", 403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def current_user_can_assign_role(role):
    user = _signed_in_user()
    return bool(
        user
        and (
            workspace_access_level(user) == "initial_owner"
            or has_workspace_permission(user, "admin.manage_roles")
        )
    )


# ---------------------------------------------------------------------------
# ORGANIZATION / MODULES
# Each module declares its own resource_type slug — this is what
# RoleScope.scope_type gets set to for a branch-level scope in that module
# (spec: "scope_type ... branch / property / site / facility / project /
# warehouse / farm / campus").
# ---------------------------------------------------------------------------

ORGANIZATION = {"id": 1, "name": "ABC Holdings"}

MODULES = [
    {"id": "mod-property", "code": "property", "name": "Property Management", "resource_type": "property", "resource_label": "Property"},
    {"id": "mod-retail", "code": "retail", "name": "Retail & Commerce", "resource_type": "branch", "resource_label": "Branch"},
    {"id": "mod-construction", "code": "construction", "name": "Construction", "resource_type": "site", "resource_label": "Site / Project"},
    {"id": "mod-hospitality", "code": "hospitality", "name": "Hospitality", "resource_type": "facility", "resource_label": "Property / Facility"},
]
RESOURCES = [
    {"id": 1, "module_id": "mod-property", "name": "Westlands Apartments"},
    {"id": 2, "module_id": "mod-property", "name": "Kilimani Apartments"},
    {"id": 3, "module_id": "mod-property", "name": "Riverside Apartments"},
    {"id": 4, "module_id": "mod-retail", "name": "Nairobi Branch"},
    {"id": 5, "module_id": "mod-retail", "name": "Kiambu Branch"},
    {"id": 6, "module_id": "mod-construction", "name": "Riverside Project"},
    {"id": 7, "module_id": "mod-construction", "name": "Athi River Site"},
    {"id": 8, "module_id": "mod-hospitality", "name": "Nairobi Hotel"},
]


def get_module(module_id):
    return next((m for m in MODULES if m["id"] == module_id), None)


def _organization_context():
    email = session.get("email")
    if not email:
        return None
    from ..models.core.users import User as CoreUser
    user = CoreUser.query.filter_by(email=email).first()
    return user.organization if user and user.organization_id else None


def _enabled_module_catalog():
    organization = _organization_context()
    if not organization:
        return []

    from ..models.core.modules import Module as CoreModule
    from ..models.core.organization_modules import OrganizationModule, ModuleSubscriptionStatus

    links = OrganizationModule.query.filter_by(organization_id=organization.id).all()
    now = datetime.utcnow()
    enabled_ids = {
        link.module_id for link in links
        if link.status in (ModuleSubscriptionStatus.ACTIVE, ModuleSubscriptionStatus.TRIAL)
        and (link.expires_at is None or link.expires_at > now)
    }
    active_modules = CoreModule.query.filter(CoreModule.id.in_(enabled_ids)).order_by(CoreModule.name).all() if enabled_ids else []
    catalog = []
    for module in active_modules:
        match = next((item for item in MODULES if item["name"].casefold() == module.name.casefold()), None)
        if match:
            catalog.append({**match, "name": module.name, "database_id": module.id})

    scope = getattr(organization.management_scope, "value", organization.management_scope)
    if scope != "multi_domain" and len(catalog) > 1:
        business_type = (organization.business_type or "").casefold()
        matching = [
            item for item in catalog
            if item["name"].casefold() in business_type or item["code"].casefold() in business_type
        ]
        catalog = matching[:1] if matching else catalog[:1]
    return catalog


def _static_module_id(database_id):
    module = next(
        (
            item for item in _enabled_module_catalog()
            if item["database_id"] == database_id
        ),
        None,
    )
    return module["id"] if module else None


def _employee_record(employee_id):
    try:
        numeric_id = int(employee_id)
    except (TypeError, ValueError):
        return None
    organization = _organization_context()
    if not organization:
        return None
    from ..models.core.employees import Employee as CoreEmployee
    employee = CoreEmployee.query.filter_by(id=numeric_id, organization_id=organization.id).first()
    if not employee:
        return None
    profile = employee.profile
    module = next(
        (item for item in _enabled_module_catalog() if profile and item["database_id"] == profile.module_id),
        None,
    )
    unit = profile.branch if profile and profile.branch_id else None
    return {
        "id": str(employee.id),
        "name": employee.full_name,
        "phone": employee.phone,
        "email": employee.email,
        "status": (employee.employment_status or "Active").lower(),
        "module_id": module["id"] if module else None,
        "unit_id": unit.id if unit else None,
        "unit_name": unit.name if unit else None,
    }


def _employee_model(employee_id):
    try:
        numeric_id = int(employee_id)
    except (TypeError, ValueError):
        return None
    organization = _organization_context()
    if not organization:
        return None
    return CoreEmployee.query.filter_by(
        id=numeric_id, organization_id=organization.id
    ).first()


def resources_for_module(module_id):
    module = next((item for item in _enabled_module_catalog() if item["id"] == module_id), None)
    if not module:
        return []
    organization_id = _organization_context().id
    if module["code"] == "property":
        from ..models.modules.property.properties import Property
        rows = Property.query.filter_by(
            organization_id=organization_id, is_active=True
        ).order_by(Property.name).all()
    elif module["code"] == "construction":
        from ..models.modules.construction.projects import ConstructionSite
        rows = ConstructionSite.query.filter_by(
            organization_id=organization_id, archived_at=None
        ).order_by(ConstructionSite.name).all()
    else:
        from ..models.core.branches import Branch
        rows = Branch.query.filter_by(
            organization_id=organization_id,
            module_id=module["database_id"],
            is_active=True,
        ).order_by(Branch.name).all()
    return [{"id": row.id, "name": row.name} for row in rows]


def get_resource(resource_id):
    organization = _organization_context()
    if organization:
        from ..models.core.branches import Branch
        try:
            branch = Branch.query.filter_by(
                id=int(resource_id), organization_id=organization.id
            ).first()
        except (TypeError, ValueError):
            branch = None
        if branch:
            return {"id": branch.id, "name": branch.name}
    for module in _enabled_module_catalog():
        resource = next(
            (item for item in resources_for_module(module["id"]) if str(item["id"]) == str(resource_id)),
            None,
        )
        if resource:
            return resource
    return None


# ---------------------------------------------------------------------------
# PERMISSIONS (Permission model: code, name, description, category,
# module_id nullable, action)
# ---------------------------------------------------------------------------

def _perm(code, name, category, action, module_id, description=None):
    return {"id": next(_permission_id_counter), "code": code, "name": name, "description": description,
            "category": category, "module_id": module_id, "action": action}


PERMISSIONS = [
    _perm("dashboard.view", "View Dashboard", "Operations", "view", None),
    _perm("people.view", "View People", "People", "view", None),
    _perm("finance.view", "View Finance", "Finance", "view", None),
    _perm("reports.view", "View Reports", "Reports", "view", None),
    _perm("admin.manage_users", "Manage Users", "Administration", "manage", None),
    _perm("admin.manage_roles", "Manage Roles", "Administration", "manage", None),
    _perm("admin.manage_permissions", "Manage Permissions", "Administration", "manage", None),

    _perm("property.properties.view", "View Properties", "Operations", "view", "mod-property"),
    _perm("property.properties.edit", "Edit Properties", "Operations", "edit", "mod-property"),
    _perm("property.tenants.view", "View Tenants", "People", "view", "mod-property"),
    _perm("property.rent.collect", "Collect Rent", "Finance", "collect", "mod-property"),
    _perm("property.rent.refund", "Refund Rent", "Finance", "refund", "mod-property"),
    _perm("property.maintenance.assign", "Assign Maintenance", "Operations", "assign", "mod-property"),
    _perm("property.reports.export", "Export Property Reports", "Reports", "export", "mod-property"),

    _perm("retail.products.view", "View Products", "Operations", "view", "mod-retail"),
    _perm("retail.sales.create", "Create Sales", "Operations", "create", "mod-retail"),
    _perm("retail.pos.open", "Open POS Till", "Operations", "manage", "mod-retail"),
    _perm("retail.stock.manage", "Manage Stock", "Operations", "manage", "mod-retail"),
    _perm("retail.reports.export", "Export Retail Reports", "Reports", "export", "mod-retail"),

    _perm("construction.projects.view", "View Projects", "Operations", "view", "mod-construction"),
    _perm("construction.projects.edit", "Edit Projects", "Operations", "edit", "mod-construction"),
    _perm("construction.materials.receive", "Receive Materials", "Operations", "manage", "mod-construction"),
    _perm("construction.budgets.view", "View Budgets", "Finance", "view", "mod-construction"),

    _perm("hospitality.rooms.view", "View Rooms", "Operations", "view", "mod-hospitality"),
    _perm("hospitality.reservations.create", "Create Reservations", "Operations", "create", "mod-hospitality"),
    _perm("hospitality.billing.view", "View Billing", "Finance", "view", "mod-hospitality"),
]


def get_permission(permission_id):
    try:
        numeric_id = int(permission_id)
    except (TypeError, ValueError):
        return None
    return CorePermission.query.filter_by(id=numeric_id).first()


def get_permission_by_code(code):
    return CorePermission.query.filter_by(code=code).first()


def permissions_for_scope(module_id):
    """System permissions when module_id is None, else that module's own
    permission catalog — this is exactly the list the role-override dialog
    shows beneath the role's pre-checked baseline."""
    if module_id is None:
        return CorePermission.query.filter_by(module_id=None).order_by(CorePermission.category, CorePermission.name).all()
    module = next((item for item in _enabled_module_catalog() if item["id"] == module_id), None)
    if module is None:
        return []
    return CorePermission.query.filter_by(module_id=module["database_id"]).order_by(
        CorePermission.category, CorePermission.name
    ).all()


# ---------------------------------------------------------------------------
# ROLES (Role model: code, name, description, status, module_id nullable,
# organization_id nullable [None = built-in], is_system)
# ---------------------------------------------------------------------------

def _role(code, name, description, module_id, is_system=True, organization_id=None):
    return {"id": next(_role_id_counter), "code": code, "name": name, "description": description,
            "status": "Active", "module_id": module_id, "organization_id": organization_id, "is_system": is_system}


SYSTEM_ROLES = [
    _role("owner", "Owner", "Has full control over the organization, including users, modules, billing, and settings.", None),
    _role("administrator", "Administrator", "Manages users, roles, system configuration, and organizational settings.", None),
    _role("manager", "Manager", "Oversees daily operations and manages staff and business activities.", None),
    _role("supervisor", "Supervisor", "Supervises teams and monitors assigned operational activities.", None),
    _role("staff", "Staff", "Performs assigned day-to-day operational tasks.", None),
    _role("operator", "Operator", "Operates specific business modules such as POS, Agriculture, or Fleet.", None),
    _role("accountant", "Accountant", "Manages financial records, payments, invoices, and accounting reports.", None),
    _role("auditor", "Auditor", "Reviews transactions, activities, and compliance for auditing purposes.", None),
    _role("customer_support", "Customer Support", "Handles customer inquiries, support requests, and issue resolution.", None),
    _role("viewer", "Viewer", "Has read-only access to authorized information.", None),
]

MODULE_ROLES = [
    # Property Management — descriptions as supplied
    _role("property.property_manager", "Property Manager", "Manages properties, tenants, leases, rent collection, and maintenance.", "mod-property"),
    _role("property.caretaker", "Caretaker", "Handles day-to-day property operations and tenant support.", "mod-property"),
    _role("property.leasing_officer", "Leasing Officer", "Handles property marketing, applications, leasing, and tenant onboarding.", "mod-property"),
    _role("property.maintenance_officer", "Maintenance Officer", "Manages maintenance requests, work orders, and property repairs.", "mod-property"),
    _role("property.security_officer", "Security Officer", "Handles property security and access-related activities.", "mod-property"),
    _role("property.cleaner", "Cleaner", "Performs cleaning and related property service activities.", "mod-property"),

    # Retail & Commerce — descriptions as supplied
    _role("retail.branch_manager", "Branch Manager", "Manages branch operations, staff, sales, inventory, and performance.", "mod-retail"),
    _role("retail.cashier", "Cashier", "Handles point-of-sale transactions, payments, and receipts.", "mod-retail"),
    _role("retail.salesperson", "Salesperson", "Handles customer sales and product-related activities.", "mod-retail"),
    _role("retail.stock_controller", "Stock Controller", "Monitors inventory levels, stock movements, and adjustments.", "mod-retail"),
    _role("retail.storekeeper", "Storekeeper", "Manages physical stock storage, receiving, issuing, and organization.", "mod-retail"),

    # Construction
    _role("construction.project_manager", "Project Manager", "Manages construction projects, budgets, contractors, and timelines.", "mod-construction"),
    _role("construction.site_engineer", "Site Engineer", "Oversees technical site execution and quality of works.", "mod-construction"),
    _role("construction.foreman", "Foreman", "Supervises on-site labour and daily work assignments.", "mod-construction"),
    _role("construction.mason", "Mason", "Performs masonry and related construction tasks.", "mod-construction"),
    _role("construction.electrician", "Electrician", "Performs electrical installation and maintenance tasks.", "mod-construction"),
    _role("construction.plumber", "Plumber", "Performs plumbing installation and maintenance tasks.", "mod-construction"),
    _role("construction.general_worker", "General Worker", "Performs general labour duties on site.", "mod-construction"),

    # Hospitality
    _role("hospitality.general_manager", "General Manager", "Oversees all hotel/facility operations, staff, and performance.", "mod-hospitality"),
    _role("hospitality.receptionist", "Receptionist", "Handles guest check-in/out, reservations, and front-desk duties.", "mod-hospitality"),
    _role("hospitality.chef", "Chef", "Manages kitchen operations and food preparation.", "mod-hospitality"),
    _role("hospitality.waiter", "Waiter", "Handles guest food and beverage service.", "mod-hospitality"),
    _role("hospitality.housekeeper", "Housekeeper", "Handles room cleaning and upkeep.", "mod-hospitality"),
    _role("hospitality.security", "Security", "Handles facility security and access-related activities.", "mod-hospitality"),
]

CUSTOM_ROLES = []  # organization-created, starts empty — "Create Custom Role" appends here


def all_roles():
    return SYSTEM_ROLES + MODULE_ROLES + CUSTOM_ROLES


def get_role(role_id):
    try:
        numeric_id = int(role_id)
    except (TypeError, ValueError):
        return None
    organization = _organization_context()
    if not organization:
        return None
    return CoreRole.query.filter(
        CoreRole.id == numeric_id,
        or_(
            CoreRole.organization_id.is_(None),
            CoreRole.organization_id == organization.id,
        ),
    ).first()


def _coerce_role_id(role_id):
    """Role ids are ints (Integer PK) but arrive from JSON/URL as strings —
    normalize once here rather than at every call site."""
    try:
        return int(role_id)
    except (TypeError, ValueError):
        return role_id


# role_permissions association table — role_id -> [permission codes]
ROLE_PERMISSIONS = {}
ROLE_PERMISSION_CODES = {}


def _wire_role_permissions():
    def ids(codes):
        return codes

    by_code = {r["code"]: r["id"] for r in all_roles()}
    mapping_by_code = {
        "owner": ["dashboard.view", "people.view", "finance.view", "reports.view",
                  "admin.manage_users", "admin.manage_roles", "admin.manage_permissions"],
        "administrator": ["dashboard.view", "people.view", "reports.view", "admin.manage_users", "admin.manage_roles"],
        "manager": ["dashboard.view", "people.view", "reports.view"],
        "supervisor": ["dashboard.view", "people.view"],
        "staff": ["dashboard.view"],
        "operator": ["dashboard.view"],
        "accountant": ["dashboard.view", "finance.view", "reports.view"],
        "auditor": ["dashboard.view", "reports.view"],
        "customer_support": ["dashboard.view", "people.view"],
        "viewer": ["dashboard.view"],

        "property.property_manager": ["property.properties.view", "property.properties.edit", "property.tenants.view",
                                       "property.rent.collect", "property.maintenance.assign", "property.reports.export",
                                       "messages.view", "messages.send"],
        "property.caretaker": ["property.properties.view", "property.maintenance.assign"],
        "property.leasing_officer": ["property.properties.view", "property.tenants.view"],
        "property.maintenance_officer": ["property.properties.view", "property.maintenance.assign"],
        "property.security_officer": ["property.properties.view"],
        "property.cleaner": ["property.properties.view"],

        "retail.branch_manager": [
            "retail.view", "retail.units.create", "retail.units.archive", "retail.products.view", "retail.products.create", "retail.products.edit",
            "retail.products.delete", "retail.inventory.view", "retail.inventory.receive",
            "retail.inventory.adjust", "retail.inventory.transfer", "retail.sales.view",
            "retail.sales.create", "retail.sales.cancel", "retail.sales.refund",
            "retail.pos.open", "retail.pos.close", "retail.suppliers.view",
            "retail.suppliers.manage", "retail.customers.view", "retail.customers.manage",
        ],
        "retail.cashier": [
            "retail.view", "retail.products.view", "retail.sales.create", "retail.pos.open",
        ],
        "retail.salesperson": [
            "retail.view", "retail.products.view", "retail.sales.view", "retail.sales.create",
        ],
        "retail.stock_controller": [
            "retail.view", "retail.products.view", "retail.products.edit", "retail.inventory.view",
            "retail.inventory.receive", "retail.inventory.adjust",
            "retail.inventory.transfer",
        ],
        "retail.storekeeper": [
            "retail.view", "retail.products.view", "retail.inventory.view",
            "retail.inventory.receive", "retail.inventory.adjust",
        ],

        "construction.project_manager": ["construction.projects.view", "construction.projects.edit", "construction.materials.receive", "construction.budgets.view"],
        "construction.site_engineer": ["construction.projects.view", "construction.projects.edit"],
        "construction.foreman": ["construction.projects.view", "construction.materials.receive"],
        "construction.mason": ["construction.projects.view"],
        "construction.electrician": ["construction.projects.view"],
        "construction.plumber": ["construction.projects.view"],
        "construction.general_worker": ["construction.projects.view"],

        "hospitality.general_manager": ["hospitality.rooms.view", "hospitality.reservations.create", "hospitality.billing.view"],
        "hospitality.receptionist": ["hospitality.rooms.view", "hospitality.reservations.create"],
        "hospitality.chef": ["hospitality.rooms.view"],
        "hospitality.waiter": ["hospitality.rooms.view"],
        "hospitality.housekeeper": ["hospitality.rooms.view"],
        "hospitality.security": ["hospitality.rooms.view"],
    }
    for code, perm_codes in mapping_by_code.items():
        role_id = by_code.get(code)
        if role_id:
            ROLE_PERMISSIONS[role_id] = ids(perm_codes)
            ROLE_PERMISSION_CODES[code] = perm_codes


_wire_role_permissions()


def role_baseline_permission_codes(role_id):
    role = get_role(role_id)
    return [permission.code for permission in role.permissions] if role else []


def sync_builtin_role_permissions():
    """Apply the declared baseline bundles to seeded system roles once."""
    for role_code, permission_codes in ROLE_PERMISSION_CODES.items():
        role = CoreRole.query.filter_by(code=role_code, is_system=True).first()
        if role is None:
            continue

        if not role.permissions:
            role.permissions = CorePermission.query.filter(
                CorePermission.code.in_(permission_codes)
            ).all()
            continue

        # The workspace owner is the bootstrap role used during registration.
        # Preserve any additional permissions, but restore missing baseline
        # permissions if a legacy or partially seeded row already has a bundle.
        if role_code == "owner":
            existing_codes = {permission.code for permission in role.permissions}
            missing_codes = set(permission_codes) - existing_codes
            if missing_codes:
                role.permissions.extend(
                    CorePermission.query.filter(
                        CorePermission.code.in_(missing_codes)
                    ).all()
                )
            continue

        # Existing installations already have a populated Property Manager
        # bundle. Add the two newly supported customer-message permissions
        # without resetting any other role permissions or overrides.
        if role_code == "property.property_manager":
            message_codes = {"messages.view", "messages.send"}
            existing_codes = {permission.code for permission in role.permissions}
            missing_codes = message_codes - existing_codes
            if missing_codes:
                role.permissions.extend(
                    CorePermission.query.filter(
                        CorePermission.code.in_(missing_codes)
                    ).all()
                )
        if role_code == "retail.branch_manager":
            retail_codes = {"retail.units.create", "retail.units.archive"}
            existing_codes = {permission.code for permission in role.permissions}
            missing_codes = retail_codes - existing_codes
            if missing_codes:
                role.permissions.extend(
                    CorePermission.query.filter(
                        CorePermission.code.in_(missing_codes)
                    ).all()
                )
    db.session.commit()


# ---------------------------------------------------------------------------
# EMPLOYEES / DOMAIN PEOPLE (unchanged shape from v1)
# ---------------------------------------------------------------------------

EMPLOYEES = [
    {"id": "emp-001", "name": "John Mwangi", "phone": "0712345678", "email": "john.mwangi@abcholdings.co.ke", "status": "active"},
    {"id": "emp-002", "name": "Faith Wambui", "phone": "0723456789", "email": "faith.wambui@abcholdings.co.ke", "status": "active"},
    {"id": "emp-003", "name": "Peter Otieno", "phone": "0734567890", "email": "peter.otieno@abcholdings.co.ke", "status": "active"},
    {"id": "emp-004", "name": "Lucy Achieng", "phone": "0745678901", "email": "lucy.achieng@abcholdings.co.ke", "status": "active"},
    {"id": "emp-005", "name": "Samuel Kiptoo", "phone": "0756789012", "email": None, "status": "active"},
]

TENANTS = [
    {"id": "tenant-001", "name": "Mary Wanjiku", "phone": "0767890123", "email": "mary.wanjiku@example.com", "unit_ref": "Westlands Apartments — A102"},
    {"id": "tenant-002", "name": "David Kariuki", "phone": "0778901234", "email": "david.kariuki@example.com", "unit_ref": "Kilimani Apartments — B201"},
]
RETAIL_CUSTOMERS = [{"id": "retcust-001", "name": "Grace Mutiso", "phone": "0789012345", "email": "grace.mutiso@example.com"}]
SUPPLIERS = [
    {"id": "supplier-001", "name": "ABC Supplies Ltd", "phone": "0700111222", "email": "accounts@abcsupplies.co.ke", "supplier_type": "Construction Supplier"},
    {"id": "supplier-002", "name": "Nairobi Hardware Co.", "phone": "0700333444", "email": None, "supplier_type": "Retail Supplier"},
]
GUESTS = [{"id": "guest-001", "name": "James Kimani", "phone": "0711222333", "email": "james.kimani@example.com"}]

PERSON_TABLES = {"employee": EMPLOYEES, "tenant": TENANTS, "retail_customer": RETAIL_CUSTOMERS, "supplier": SUPPLIERS, "guest": GUESTS}
CUSTOMER_TYPE_MODULE = {
    "tenant": {"module_id": "mod-property", "label": "Tenant"},
    "retail_customer": {"module_id": "mod-retail", "label": "Retail Customer"},
    "guest": {"module_id": "mod-hospitality", "label": "Guest"},
}
SUPPLIER_TYPE_LABEL = "Supplier"

ORGANIZATION_ROLES = ["Organization Owner", "Administrator", "Manager", "Employee"]  # mirrors the earlier People form's org-role field
EMPLOYMENT_TYPES = ["Permanent", "Contract", "Casual", "Temporary", "Intern", "Volunteer", "Consultant", "Part-time"]


def get_employee(employee_id):
    return _employee_record(employee_id)


def get_person(person_type, person_id):
    if person_type == "employee":
        return get_employee(person_id)
    table = PERSON_TABLES.get(person_type)
    if table is None or person_id is None:
        return None
    return next((p for p in table if str(p["id"]) == str(person_id)), None)


# ---------------------------------------------------------------------------
# EmployeeRole / RoleScope / PermissionOverride — real-shaped in-memory rows
# ---------------------------------------------------------------------------

EMPLOYEE_ROLES = []   # {id, organization_id, employee_id, role_id, assigned_by_id, status, starts_at, expires_at, created_at, updated_at}
ROLE_SCOPES = []      # {id, organization_id, employee_role_id, module_id, scope_type, scope_id, starts_at, expires_at, created_at, updated_at}
PERMISSION_OVERRIDES = []  # {id, organization_id, employee_role_id, permission_id, role_scope_id, effect, reason, created_by_id, expires_at, created_at, updated_at}


def find_employee_role(employee_id, role_id):
    role_id = _coerce_role_id(role_id)
    return next((er for er in EMPLOYEE_ROLES if er["employee_id"] == employee_id and er["role_id"] == role_id), None)


def find_or_create_employee_role(employee_id, role_id):
    """Respects the real unique constraint: one EmployeeRole per
    (organization, employee, role). Multiple scopes for the same role
    become multiple RoleScope rows on this SAME record."""
    role_id = _coerce_role_id(role_id)
    existing = find_employee_role(employee_id, role_id)
    if existing:
        return existing
    er = {
        "id": next(_employee_role_id_counter), "organization_id": ORGANIZATION["id"],
        "employee_id": employee_id, "role_id": role_id,
        "assigned_by_id": None,
        "status": "Active", "starts_at": None, "expires_at": None,
        "created_at": TODAY.isoformat(), "updated_at": TODAY.isoformat(),
    }
    EMPLOYEE_ROLES.append(er)
    return er


def employee_roles_for(employee_id):
    return [er for er in EMPLOYEE_ROLES if er["employee_id"] == employee_id and er["status"] == "Active"]


def scopes_for_employee_role(employee_role_id):
    return [s for s in ROLE_SCOPES if s["employee_role_id"] == employee_role_id]


def find_or_create_role_scope(employee_role_id, module_id, scope_type, scope_id):
    existing = next((s for s in ROLE_SCOPES if s["employee_role_id"] == employee_role_id
                      and s["module_id"] == module_id and s["scope_type"] == scope_type and s["scope_id"] == scope_id), None)
    if existing:
        return existing
    s = {
        "id": next(_role_scope_id_counter), "organization_id": ORGANIZATION["id"],
        "employee_role_id": employee_role_id, "module_id": module_id, "scope_type": scope_type, "scope_id": scope_id,
        "starts_at": None, "expires_at": None, "created_at": TODAY.isoformat(), "updated_at": TODAY.isoformat(),
    }
    ROLE_SCOPES.append(s)
    return s


def ensure_role_scope_for_context(employee_role_id, role, scope_key, module_id=None, branch_id=None):
    """Every context for a MODULE role is an explicit RoleScope row —
    including 'ORG' (scope_type='organization', scope_id=None). This is
    what lets the same role carry BOTH an org-wide context and a
    branch-specific one as two distinct RoleScope rows without one
    silently erasing the other (the bug an earlier revision of this file
    had: representing 'ORG' as "no RoleScope row at all" made it
    indistinguishable from "no context configured yet").
    SYSTEM roles (role['module_id'] is None) never get a RoleScope row —
    they are exempt from scoping entirely; returns None for them so
    overrides attach with role_scope_id=None (true global)."""
    if role["module_id"] is None:
        return None
    if scope_key == "ORG":
        rs = find_or_create_role_scope(employee_role_id, role["module_id"], "organization", None)
    elif scope_key == "MODULE":
        module = get_module(module_id or role["module_id"])
        rs = find_or_create_role_scope(employee_role_id, module["id"], module["resource_type"], None)
    elif scope_key == "BRANCH":
        module = get_module(module_id or role["module_id"])
        rs = find_or_create_role_scope(employee_role_id, module["id"], module["resource_type"], branch_id)
    else:
        return None
    return rs["id"]


def find_role_scope_for_context(employee_role_id, role, scope_key, module_id=None, branch_id=None):
    """Read-only counterpart of ensure_role_scope_for_context, used by the
    remove/override endpoints which must not silently create a context
    that was never assigned."""
    if role["module_id"] is None:
        return None
    scopes = scopes_for_employee_role(employee_role_id)
    if scope_key == "ORG":
        return next((s for s in scopes if s["scope_type"] == "organization"), None)
    if scope_key == "MODULE":
        return next((s for s in scopes if s["module_id"] == module_id and s["scope_id"] is None and s["scope_type"] != "organization"), None)
    if scope_key == "BRANCH":
        return next((s for s in scopes if s["module_id"] == module_id and s["scope_id"] == branch_id), None)
    return None


def overrides_for(employee_role_id, role_scope_id="__any__"):
    rows = [o for o in PERMISSION_OVERRIDES if o["employee_role_id"] == employee_role_id]
    if role_scope_id != "__any__":
        rows = [o for o in rows if o["role_scope_id"] == role_scope_id]
    return rows


def set_overrides(employee_role_id, role_scope_id, granted_codes, denied_codes):
    """Replaces the override set for one (employee_role, role_scope) pair —
    this is exactly the unit the role-override dialog edits: a role as it
    applies within one particular place in the tree (System / whole module /
    one branch)."""
    global PERMISSION_OVERRIDES
    PERMISSION_OVERRIDES = [o for o in PERMISSION_OVERRIDES
                             if not (o["employee_role_id"] == employee_role_id and o["role_scope_id"] == role_scope_id)]
    for code in granted_codes:
        perm = get_permission_by_code(code)
        if not perm:
            continue
        PERMISSION_OVERRIDES.append({
            "id": next(_permission_override_id_counter), "organization_id": ORGANIZATION["id"],
            "employee_role_id": employee_role_id, "permission_id": perm["id"], "role_scope_id": role_scope_id,
            "effect": "grant", "reason": None, "created_by_id": None, "expires_at": None,
            "created_at": TODAY.isoformat(), "updated_at": TODAY.isoformat(),
        })
    for code in denied_codes:
        perm = get_permission_by_code(code)
        if not perm:
            continue
        PERMISSION_OVERRIDES.append({
            "id": next(_permission_override_id_counter), "organization_id": ORGANIZATION["id"],
            "employee_role_id": employee_role_id, "permission_id": perm["id"], "role_scope_id": role_scope_id,
            "effect": "deny", "reason": None, "created_by_id": None, "expires_at": None,
            "created_at": TODAY.isoformat(), "updated_at": TODAY.isoformat(),
        })


# ---------------------------------------------------------------------------
# EFFECTIVE PERMISSION CALCULATION — implements the precedence order from
# the PermissionOverride model's own docstring.
# ---------------------------------------------------------------------------

def effective_codes_for_employee_role_scope(employee_role_id, role_id, role_scope_id):
    assignment = db.session.get(CoreEmployeeRole, int(employee_role_id))
    organization = _organization_context()
    if not assignment or not organization or assignment.organization_id != organization.id:
        return set()
    codes = {permission.code for permission in assignment.role.permissions}
    for override in assignment.permission_overrides:
        if override.role_scope_id not in (None, role_scope_id) or not override.is_active():
            continue
        if override.effect == PermissionOverrideEffect.GRANT:
            codes.add(override.permission.code)
        else:
            codes.discard(override.permission.code)
    return codes


def get_effective_access(employee_id):
    """Flat summary (roles / inherited / granted / denied / scopes /
    effective_permission_codes) for the simple drawer view — unioned across
    every role+scope context the employee has."""
    employee = _employee_model(employee_id)
    if employee is None:
        return {
            "roles": [], "inherited_permissions": [], "granted_permissions": [],
            "denied_permissions": [], "scopes": [], "effective_permission_codes": [],
        }
    roles_out, scopes_out = [], []
    inherited, granted, denied = {}, {}, {}
    for assignment in employee.role_assignments:
        if assignment.organization_id != employee.organization_id or not assignment.is_active():
            continue
        role = assignment.role
        if role is None:
            continue
        roles_out.append({
            "employee_role_id": assignment.id, "role_id": role.id,
            "role_code": role.code, "role_name": role.name,
            "module_id": _static_module_id(role.module_id), "is_system": role.is_system,
        })
        for permission in role.permissions:
            inherited.setdefault(permission.code, {
                "code": permission.code, "name": permission.name,
                "source_role": role.name,
            })
        for scope in assignment.scopes:
            resource = get_resource(scope.scope_id) if scope.scope_id else None
            scopes_out.append({
                "id": scope.id, "employee_role_id": assignment.id,
                "role_name": role.name, "module_id": _static_module_id(scope.module_id),
                "scope_type": scope.scope_type,
                "resource_label": resource["name"] if resource else "All",
            })
        for override in assignment.permission_overrides:
            if not override.is_active():
                continue
            permission = override.permission
            target = granted if override.effect == PermissionOverrideEffect.GRANT else denied
            target[permission.code] = {"code": permission.code, "name": permission.name}

    denied_codes = set(denied)
    effective = (set(inherited) | set(granted)) - denied_codes
    return {
        "roles": roles_out,
        "inherited_permissions": [v for k, v in inherited.items() if k not in denied_codes],
        "granted_permissions": list(granted.values()),
        "denied_permissions": list(denied.values()),
        "scopes": scopes_out,
        "effective_permission_codes": sorted(effective),
    }


def get_access_tree_state(employee_id):
    """Structured for rehydrating the System/Module/Branch/Role tree editor
    exactly as the admin last left it. One entry per role, each with its
    list of contexts (ORG / whole-module / specific branch) and that
    context's own granted/denied override codes."""
    employee = _employee_model(employee_id)
    if employee is None:
        return []
    roles_tree = []
    for assignment in employee.role_assignments:
        if assignment.organization_id != employee.organization_id or not assignment.is_active():
            continue
        role = assignment.role
        if role is None:
            continue
        contexts = []
        if not assignment.scopes:
            contexts.append({
                "scope_key": "ORG", "module_id": _static_module_id(role.module_id),
                "branch_id": None, "role_scope_id": None,
                "granted": [], "denied": [],
            })
        for scope in assignment.scopes:
            scope_key = (
                "ORG" if scope.scope_type in {"organization", "org"}
                else "MODULE" if scope.scope_id is None
                else "BRANCH"
            )
            overrides = [
                item for item in assignment.permission_overrides
                if item.role_scope_id == scope.id and item.is_active()
            ]
            contexts.append({
                "scope_key": scope_key,
                "module_id": _static_module_id(scope.module_id),
                "branch_id": scope.scope_id,
                "role_scope_id": scope.id,
                "granted": [
                    item.permission.code for item in overrides
                    if item.effect == PermissionOverrideEffect.GRANT
                ],
                "denied": [
                    item.permission.code for item in overrides
                    if item.effect == PermissionOverrideEffect.DENY
                ],
            })
        roles_tree.append({
            "role_id": role.id, "role_code": role.code, "role_name": role.name,
            "module_id": _static_module_id(role.module_id),
            "employee_role_id": assignment.id, "contexts": contexts,
        })
    return roles_tree


def modules_in_use_by_employee(employee_id):
    """Drives "if the employee is not being newly created, the module
    should be picked from the employee's own" — the scope modal defaults
    to this list for an existing employee rather than all four modules."""
    employee = _employee_model(employee_id)
    if employee is None:
        return []
    module_ids = {
        assignment.role.module_id
        for assignment in employee.role_assignments
        if assignment.is_active() and assignment.role and assignment.role.module_id
    }
    return [
        module for module in _enabled_module_catalog()
        if module["database_id"] in module_ids
    ]


# Seed a couple of existing role/scope/override examples so "Manage access"
# and the module-filtering ("employee's own modules") have something real
# to show immediately.
def _seed_existing_access():
    pm_role = next(r for r in MODULE_ROLES if r["code"] == "property.property_manager")
    admin_role = next(r for r in SYSTEM_ROLES if r["code"] == "administrator")
    cashier_role = next(r for r in MODULE_ROLES if r["code"] == "retail.cashier")

    er1 = find_or_create_employee_role("emp-001", pm_role["id"])
    s1 = find_or_create_role_scope(er1["id"], "mod-property", "property", 1)  # Westlands Apartments
    set_overrides(er1["id"], s1["id"], granted_codes=["property.reports.export"], denied_codes=["property.rent.refund"])

    find_or_create_employee_role("emp-002", admin_role["id"])
    # Administrator stays org-wide: no RoleScope row needed — absence of any
    # scope row means this role applies everywhere (ORG context).

    er3 = find_or_create_employee_role("emp-003", cashier_role["id"])
    s3 = find_or_create_role_scope(er3["id"], "mod-retail", "branch", 4)  # Nairobi Branch
    set_overrides(er3["id"], s3["id"], granted_codes=[], denied_codes=["retail.stock.manage"])


# ---------------------------------------------------------------------------
# SERIALIZATION HELPERS
# ---------------------------------------------------------------------------

def success(data=None, message=""):
    return jsonify({"status": "success", "data": data if data is not None else [], "message": message})


def error(message, code=400):
    resp = jsonify({"status": "error", "message": message})
    resp.status_code = code
    return resp


def _account_person(user):
    employee = user.employee
    if employee and employee.organization_id == user.organization_id:
        if employee.employment_status == "System":
            return "general", str(employee.id), user.name, employee
        return "employee", str(employee.id), employee.full_name, employee
    return "general", None, user.name, None


def _user_by_id(user_id):
    organization = _organization_context()
    try:
        numeric_id = int(user_id)
    except (TypeError, ValueError):
        return None
    if not organization:
        return None
    return CoreUser.query.filter_by(id=numeric_id, organization_id=organization.id).first()


def _initial_owner_restriction(user):
    if user and workspace_access_level(user) == "initial_owner":
        return error(
            "The initial workspace owner cannot be suspended, deactivated, or deleted here. "
            "Workspace deletion will be managed from Profile or Settings.",
            409,
        )
    return None


def serialize_user_row(user):
    person_type, person_id, name, employee = _account_person(user)
    status = getattr(user.account_status, "value", user.account_status)
    module_id = None
    if employee and employee.profile:
        module = next(
            (item for item in _enabled_module_catalog()
             if item["database_id"] == employee.profile.module_id),
            None,
        )
        module_id = module["id"] if module else None
    return {
        "id": str(user.id),
        "name": name,
        "email": user.email,
        "phone": user.phone,
        "username": None,
        "person_type": person_type,
        "person_type_label": "Employee" if employee and employee.employment_status != "System" else "General User",
        "person_id": person_id,
        "relationship": "Employee" if employee and employee.employment_status != "System" else "General User",
        "module_id": module_id,
        "access_type": (
            "full_workspace"
            if workspace_access_level(user) == "initial_owner"
            else "rbac"
            if employee and any(
                assignment.organization_id == user.organization_id
                and assignment.is_active()
                for assignment in employee.role_assignments
            )
            else "no_access"
        ),
        "status": status,
        "created_at": user.created_at.isoformat() if user.created_at else "",
        "last_login": user.last_login.isoformat() if user.last_login else None,
        "is_initial_workspace_owner": workspace_access_level(user) == "initial_owner",
    }


def serialize_user_detail(user):
    row = serialize_user_row(user)
    employee = user.employee
    access = get_effective_access(employee.id) if employee and employee.organization_id == user.organization_id else {
        "roles": [], "inherited_permissions": [], "granted_permissions": [],
        "denied_permissions": [], "scopes": [], "effective_permission_codes": [],
    }
    row.update({
        "email_verified": user.email_verified,
        "phone_verified": user.phone_verified,
        "two_factor_enabled": user.two_factor_enabled,
        "account_setup_method": "direct",
        "delivery_channels": [],
        "password_status": "Set; securely hashed and not viewable",
        "workspace_access_level": workspace_access_level(user),
        "access": access,
        "access_tree": get_access_tree_state(employee.id) if employee else [],
    })
    return row


def serialize_role(r):
    return {
        "id": r.id, "code": r.code, "name": r.name,
        "description": r.description,
        "module_id": _static_module_id(r.module_id),
        "status": getattr(r.status, "value", r.status),
        "is_system": r.is_system,
    }


def serialize_permission(p):
    return {
        "id": p.id, "code": p.code, "name": p.name,
        "description": p.description, "category": p.category,
        "module_id": _static_module_id(p.module_id), "action": p.action,
    }


# ---------------------------------------------------------------------------
# PAGE ROUTE
# ---------------------------------------------------------------------------

@users_bp.route("/", methods=["GET"])
@require_permission("admin.manage_users")
def users_page():
    return render_template(
        "dashboard/partials/users.html",
        organization=_organization_context(),
        created_employee_id=request.args.get("created_employee_id", ""),
        created_person_type=request.args.get("created_person_type", ""),
        created_person_id=request.args.get("created_person_id", ""),
        created_customer_type=request.args.get("created_customer_type", ""),
        resume_wizard=request.args.get("resume_wizard") == "1",
    )


# ---------------------------------------------------------------------------
# USERS LIST / DETAIL / CRUD
# ---------------------------------------------------------------------------

@users_bp.route("/api", methods=["GET"])
@require_permission("admin.manage_users")
def api_list_users():
    q = request.args.get("q", "").strip().lower()
    status = request.args.get("status")
    person_type = request.args.get("person_type")
    module_id = request.args.get("module_id")
    access_type = request.args.get("access_type")
    sort = request.args.get("sort", "date_added")

    organization = _organization_context()
    if not organization:
        return error("An organization is required.", 403)
    rows = [
        serialize_user_row(user)
        for user in CoreUser.query.filter_by(organization_id=organization.id).all()
    ]
    if status and status != "all":
        rows = [r for r in rows if r["status"] == status]
    if person_type and person_type != "all":
        rows = [r for r in rows if r["person_type"] == person_type]
    if module_id and module_id != "all":
        rows = [r for r in rows if r["module_id"] == module_id]
    if access_type and access_type != "all":
        rows = [r for r in rows if r["access_type"] == access_type]
    if q:
        def matches(r):
            return q in " ".join(filter(None, [r["name"], r["email"], r["phone"], r["username"], r["relationship"]])).lower()
        rows = [r for r in rows if matches(r)]

    sort_key_map = {
        "name": lambda r: (r["name"] or "").lower(), "date_added": lambda r: r["created_at"] or "",
        "last_login": lambda r: r["last_login"] or "", "status": lambda r: r["status"], "person_type": lambda r: r["person_type"],
    }
    rows.sort(key=sort_key_map.get(sort, sort_key_map["date_added"]), reverse=sort in ("date_added", "last_login"))
    return success(rows)


@users_bp.route("/<user_id>", methods=["GET"])
@require_permission("admin.manage_users")
def api_get_user(user_id):
    u = _user_by_id(user_id)
    if not u:
        return error("User not found.", 404)
    return success(serialize_user_detail(u))


@users_bp.route("/api/meta", methods=["GET"])
@require_permission("admin.manage_users")
def api_meta():
    organization = _organization_context()
    modules = _enabled_module_catalog()
    enabled_module_ids = {module["id"] for module in modules}
    customer_types = [
        {"value": key, "label": value["label"], "module_id": value["module_id"]}
        for key, value in CUSTOMER_TYPE_MODULE.items()
        if key == "tenant" and value["module_id"] in enabled_module_ids
    ]
    person_types = [
        {"value": "employee", "label": "Employee", "help": "Link an enrolled employee and create an active login account."},
        {"value": "supplier", "label": "Supplier", "help": "An organization supplier record. No internal login account is created; mobile-app access will use an invitation code."},
        {"value": "customer", "label": "Customer", "help": "Link an active Property Management tenant. No internal login account is created; mobile-app access will use an invitation code."},
        {"value": "general", "label": "General User / Viewer", "help": "Create an active login account not tied to an employee record."},
    ]
    if not customer_types:
        person_types = [person_type for person_type in person_types if person_type["value"] != "customer"]
    return success({
        "person_types": person_types,
        "customer_types": customer_types,
        "statuses": ["Active", "Pending", "Suspended", "Locked", "Deactivated"],
        "access_types": ["full_workspace", "rbac", "no_access"],
        "modules": modules,
        "management_scope": getattr(organization.management_scope, "value", organization.management_scope) if organization else "single_domain",
        "multi_domain": bool(organization and getattr(organization.management_scope, "value", organization.management_scope) == "multi_domain"),
        "organization_roles": ORGANIZATION_ROLES,
        "employment_types": EMPLOYMENT_TYPES,
        "sort_options": ["name", "date_added", "last_login", "status", "person_type"],
    })


@users_bp.route("/api", methods=["POST"])
@require_permission("admin.manage_users")
def api_create_user():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error("Submit user details as a JSON object.")
    person_type = payload.get("person_type")
    if person_type in ("supplier", "customer"):
        return error(
            "Supplier and customer records use the mobile invitation-code flow, not internal login-account creation.",
            409,
        )
    if person_type not in ("employee", "general"):
        return error("person_type must be employee or general.")

    organization = _organization_context()
    if not organization:
        return error("An organization is required.", 403)

    email_value = payload.get("email")
    phone_value = payload.get("phone")
    password = payload.get("password")
    if not isinstance(email_value, str) or not isinstance(password, str):
        return error("A login email and password are required.")
    if phone_value is not None and not isinstance(phone_value, str):
        return error("Enter a valid phone number.")
    email = email_value.strip().lower()
    phone = (phone_value or "").strip() or None
    if not email or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        return error("Enter a valid login email address.")
    if len(password) < 8:
        return error("The password must be at least 8 characters.")
    if CoreUser.query.filter(db.func.lower(CoreUser.email) == email).first():
        return error("An account already uses this email address.", 409)
    if phone and CoreUser.query.filter_by(phone=phone).first():
        return error("An account already uses this phone number.", 409)

    employee = None
    if person_type == "employee":
        try:
            employee_id = int(payload.get("existing_person_id"))
        except (TypeError, ValueError):
            employee_id = None
        if employee_id is None:
            return error("Create the employee from People > Employees before linking a user account.")
        from ..models.core.employees import Employee
        employee = Employee.query.filter_by(
            id=employee_id,
            organization_id=organization.id,
        ).first()
        if not employee:
            return error("Selected employee does not exist in this organization.", 404)
        if employee.user_id:
            return error("This employee already has a login account.", 409)
        name = employee.full_name
        phone = phone or employee.phone
        if phone and CoreUser.query.filter_by(phone=phone).first():
            return error("An account already uses this phone number.", 409)
    else:
        name_value = payload.get("name")
        if not isinstance(name_value, str):
            return error("Enter the user's full name.")
        name = name_value.strip()
        if not name:
            return error("Enter the user's full name.")

    user = CoreUser(
        name=name,
        email=email,
        phone=phone,
        password_hash=generate_password_hash(password),
        email_verified=False,
        phone_verified=False,
        two_factor_enabled=False,
        account_status=AccountStatus.ACTIVE,
        organization_id=organization.id,
    )
    try:
        db.session.add(user)
        db.session.flush()
        if employee:
            employee.user_id = user.id
            employee.can_login = True
        else:
            employee = CoreEmployee(
                organization_id=organization.id,
                user_id=user.id,
                full_name=name,
                email=email,
                phone=phone,
                employment_status="System",
                can_login=True,
            )
            db.session.add(employee)
            db.session.flush()
        role_assignments = payload.get("role_assignments") or []
        if role_assignments:
            assignment_error = _apply_role_assignments(employee.id, role_assignments)
            if assignment_error:
                db.session.rollback()
                return error(assignment_error, 422)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error("The login email or phone number is already in use.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("User account creation failed.")
        return error("Unable to create the user account.", 500)

    return success(serialize_user_detail(user), "Login account created and ready to use.")


def _apply_role_assignments(employee_id, role_assignments):
    organization = _organization_context()
    employee = _employee_model(employee_id)
    if not organization or not employee:
        return "Employee not found in this organization."
    if not isinstance(role_assignments, list):
        return "Role assignments must be a list."
    if len(role_assignments) > 50:
        return "No more than 50 roles can be assigned at once."
    current_user = _signed_in_user()
    for assignment in role_assignments:
        if not isinstance(assignment, dict):
            return "Each role assignment must be an object."
        role = get_role(assignment.get("role_id"))
        if not role:
            return f"Unknown role: {assignment.get('role_id')}."
        if role.code == "owner":
            return "The initial workspace owner role cannot be assigned to another user."
        if not current_user_can_assign_role(role):
            return "You are not permitted to assign roles."
        if role.status != RoleStatus.ACTIVE:
            return "Disabled roles cannot be assigned."
        if role.organization_id not in (None, organization.id):
            return "The selected role belongs to another organization."
        if role.module_id and not any(
            item["database_id"] == role.module_id for item in _enabled_module_catalog()
        ):
            return "The role's business module is not enabled for this organization."

        role_assignment = CoreEmployeeRole.query.filter_by(
            organization_id=organization.id,
            employee_id=employee.id,
            role_id=role.id,
        ).first()
        if role_assignment is None:
            role_assignment = CoreEmployeeRole(
                organization_id=organization.id,
                employee_id=employee.id,
                role_id=role.id,
                assigned_by_id=current_user.id if current_user else None,
                status=EmployeeRoleStatus.ACTIVE,
            )
            db.session.add(role_assignment)
            db.session.flush()

        contexts = assignment.get("contexts") or []
        if not isinstance(contexts, list) or any(not isinstance(item, dict) for item in contexts):
            return "Role scopes must be a list of scope objects."
        if role.module_id and not contexts:
            return "Choose at least one scope for this module role."
        for context in contexts:
            scope = _role_scope_for_context(
                organization.id, role_assignment, role, context
            )
            if scope is None and role.module_id is not None:
                return "The selected role scope is invalid."
            granted = context.get("granted") or []
            denied = context.get("denied") or []
            if not isinstance(granted, list) or not isinstance(denied, list):
                return "Permission grants and denials must be lists."
            if granted or denied:
                if not current_user_has_permission("admin.manage_permissions"):
                    return "You are not permitted to configure permission overrides."
                message = _replace_permission_overrides(
                    role_assignment, scope,
                    granted,
                    denied,
                )
                if message:
                    return message
    return None


def _role_scope_for_context(organization_id, assignment, role, context):
    if role.module_id is None:
        if context.get("scope_key", "ORG") != "ORG":
            return None
        return None

    module = next(
        (item for item in _enabled_module_catalog() if item["database_id"] == role.module_id),
        None,
    )
    if module is None:
        return None
    context_module_id = context.get("module_id") or module["id"]
    selected_module = next(
        (item for item in _enabled_module_catalog() if item["id"] == context_module_id),
        None,
    )
    if selected_module is None or selected_module["database_id"] != role.module_id:
        return None

    scope_key = context.get("scope_key", "ORG")
    scope_type = "organization"
    scope_id = None
    if scope_key == "MODULE":
        scope_type = "module"
    elif scope_key == "BRANCH":
        try:
            scope_id = int(context.get("branch_id"))
        except (TypeError, ValueError):
            return None
        resource = next(
            (item for item in resources_for_module(module["id"]) if item["id"] == scope_id),
            None,
        )
        if resource is None:
            return None
        scope_type = module["resource_type"]
    elif scope_key != "ORG":
        return None

    existing = CoreRoleScope.query.filter_by(
        organization_id=organization_id,
        employee_role_id=assignment.id,
        module_id=module["database_id"],
        scope_type=scope_type,
        scope_id=scope_id,
    ).first()
    if existing:
        return existing
    scope = CoreRoleScope(
        organization_id=organization_id,
        employee_role_id=assignment.id,
        module_id=module["database_id"],
        scope_type=scope_type,
        scope_id=scope_id,
    )
    db.session.add(scope)
    db.session.flush()
    return scope


def _replace_permission_overrides(assignment, scope, granted_codes, denied_codes):
    if not isinstance(granted_codes, list) or not isinstance(denied_codes, list):
        return "Permission grants and denials must be lists."
    if any(not isinstance(code, str) or not code for code in granted_codes + denied_codes):
        return "Permission codes must be non-empty strings."
    granted_codes = set(granted_codes)
    denied_codes = set(denied_codes)
    if granted_codes & denied_codes:
        return "A permission cannot be both granted and denied in the same scope."
    codes = granted_codes | denied_codes
    permissions = {
        item.code: item for item in CorePermission.query.filter(
            CorePermission.code.in_(codes)
        ).all()
    } if codes else {}
    if set(permissions) != codes:
        return "One or more selected permissions are unavailable."
    role_module_id = assignment.role.module_id if assignment.role else None
    for permission in permissions.values():
        if permission.module_id not in (None, role_module_id):
            return "Permission overrides must belong to the assigned role's scope."

    query = CorePermissionOverride.query.filter_by(
        organization_id=assignment.organization_id,
        employee_role_id=assignment.id,
    )
    if scope is None:
        query = query.filter(CorePermissionOverride.role_scope_id.is_(None))
    else:
        query = query.filter_by(role_scope_id=scope.id)
    query.delete(synchronize_session=False)
    current_user = _signed_in_user()
    for code, effect in [
        *((code, PermissionOverrideEffect.GRANT) for code in granted_codes),
        *((code, PermissionOverrideEffect.DENY) for code in denied_codes),
    ]:
        db.session.add(CorePermissionOverride(
            organization_id=assignment.organization_id,
            employee_role_id=assignment.id,
            permission_id=permissions[code].id,
            role_scope_id=scope.id if scope else None,
            effect=effect,
            created_by_id=current_user.id if current_user else None,
        ))
    return None


@users_bp.route("/<user_id>/deactivate", methods=["POST"])
@require_permission("admin.manage_users")
def api_deactivate_user(user_id):
    u = _user_by_id(user_id)
    if not u:
        return error("User not found.", 404)
    restriction = _initial_owner_restriction(u)
    if restriction:
        return restriction
    payload = request.get_json(silent=True) or {}
    status = getattr(u.account_status, "value", u.account_status)
    u.account_status = (
        AccountStatus.ACTIVE
        if status != "Active" and payload.get("reactivate")
        else AccountStatus.DEACTIVATED
    )
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("User account status update failed.")
        return error("Unable to update the user account.", 500)
    is_active = u.account_status == AccountStatus.ACTIVE
    return success(serialize_user_row(u), "User account reactivated." if is_active else "User account deactivated.")


@users_bp.route("/<user_id>/suspend", methods=["POST"])
@require_permission("admin.manage_users")
def api_suspend_user(user_id):
    u = _user_by_id(user_id)
    if not u:
        return error("User not found.", 404)
    restriction = _initial_owner_restriction(u)
    if restriction:
        return restriction
    u.account_status = AccountStatus.SUSPENDED
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("User suspension failed.")
        return error("Unable to suspend the user account.", 500)
    return success(serialize_user_row(u), "User account suspended.")


@users_bp.route("/<user_id>/delete", methods=["POST"])
@require_permission("admin.manage_users")
def api_delete_user(user_id):
    u = _user_by_id(user_id)
    if not u:
        return error("User not found.", 404)
    restriction = _initial_owner_restriction(u)
    if restriction:
        return restriction
    employee = u.employee
    if employee:
        employee.user_id = None
        employee.can_login = False
    for tenant in u.property_tenants:
        tenant.user_id = None
    try:
        db.session.delete(u)
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("User account deletion failed.")
        return error("Unable to delete the user account.", 500)
    return success(None, "User account deleted. The underlying person record and all historical business records were preserved.")


# ---------------------------------------------------------------------------
# PEOPLE LOOKUP
# ---------------------------------------------------------------------------

@users_bp.route("/people/<person_type>", methods=["GET"])
@require_permission("admin.manage_users")
def api_list_people(person_type):
    if person_type == "employee":
        organization = _organization_context()
        if not organization:
            return success([])
        from ..models.core.employees import Employee as CoreEmployee
        employees = CoreEmployee.query.filter_by(
            organization_id=organization.id,
            user_id=None,
        ).order_by(CoreEmployee.full_name).all()
        modules_by_database_id = {
            module["database_id"]: module for module in _enabled_module_catalog()
        }
        rows = []
        for employee in employees:
            profile = employee.profile
            module = modules_by_database_id.get(profile.module_id) if profile else None
            unit = profile.branch if profile and profile.branch_id else None
            rows.append({
                "id": str(employee.id),
                "name": employee.full_name,
                "phone": employee.phone,
                "email": employee.email,
                "status": (employee.employment_status or "Active").lower(),
                "module_id": module["id"] if module else None,
                "unit_id": unit.id if unit else None,
                "unit_name": unit.name if unit else None,
            })
        return success(rows)

    if person_type == "supplier":
        organization = _organization_context()
        if not organization:
            return success([])
        from ..models.core.suppliers import Supplier as CoreSupplier

        modules_by_database_id = {
            str(module["database_id"]): module for module in _enabled_module_catalog()
        }
        enabled_module_ids = set(modules_by_database_id)
        if not enabled_module_ids:
            return success([])
        suppliers = CoreSupplier.query.filter_by(
            organization_id=organization.id,
            user_id=None,
            connection_id=None,
        ).order_by(CoreSupplier.business_name).all()
        rows = []
        for supplier in suppliers:
            associated_module_ids = supplier.module_ids or ([supplier.module_id] if supplier.module_id else [])
            associated_module_ids = [str(module_id) for module_id in associated_module_ids]
            if associated_module_ids and not enabled_module_ids.intersection(associated_module_ids):
                continue
            modules = [
                modules_by_database_id[module_id]
                for module_id in associated_module_ids
                if module_id in modules_by_database_id
            ]
            rows.append({
                "id": str(supplier.id),
                "name": supplier.business_name,
                "phone": supplier.phone,
                "email": supplier.email,
                "status": (supplier.status or "Active").lower(),
                "supplier_type": supplier.category,
                "module_id": modules[0]["id"] if modules else None,
                "module_name": ", ".join(module["name"] for module in modules),
            })
        return success(rows)

    if person_type == "customer":
        customer_type = request.args.get("customer_type")
        enabled_module_ids = {module["id"] for module in _enabled_module_catalog()}
        if customer_type != "tenant":
            return error("Only tenant customer records are currently supported.", 403)
        if CUSTOMER_TYPE_MODULE[customer_type]["module_id"] not in enabled_module_ids:
            return error("This customer type is not enabled for the organization.", 403)
        organization = _organization_context()
        if not organization:
            return success([])
        from ..models.modules.property.tenants import Tenant
        records = Tenant.query.filter_by(
            organization_id=organization.id,
            user_id=None,
            connection_id=None,
        ).filter(Tenant.status.in_(("Active", "active"))).order_by(Tenant.legal_name).all()
        return success([
            {
                "id": str(record.id),
                "name": record.legal_name,
                "phone": record.phone,
                "email": record.email,
                "status": (record.status or "Active").lower(),
                "unit_ref": record.unit_reference,
                "module_id": CUSTOMER_TYPE_MODULE[customer_type]["module_id"],
            }
            for record in records
        ])
    elif person_type in PERSON_TABLES:
        table = PERSON_TABLES[person_type]
    else:
        return error("Unknown person type.")

    organization = _organization_context()
    if not organization:
        return error("An organization is required.", 403)
    linked_ids = set()
    only_unlinked = request.args.get("unlinked_only", "true") == "true"
    rows = []
    for p in table:
        row = dict(p)
        row["already_has_user"] = str(p["id"]) in linked_ids
        if not only_unlinked or not row["already_has_user"]:
            rows.append(row)
    return success(rows)


@users_bp.route("/people/<person_type>/<person_id>", methods=["GET"])
@require_permission("admin.manage_users")
def api_get_person(person_type, person_id):
    if person_type not in PERSON_TABLES:
        return error("Unknown person type.")
    p = get_person(person_type, person_id)
    if not p:
        return error("Person not found.", 404)
    return success(p)


@users_bp.route("/api/mobile-connection", methods=["POST"])
@require_permission("admin.manage_users")
def api_stage_mobile_connection():
    payload = request.get_json(silent=True) or {}
    person_type = payload.get("person_type")
    person_id = str(payload.get("person_id") or "").strip()
    customer_type = payload.get("customer_type")
    organization = _organization_context()
    if not organization:
        return error("An organization is required.", 403)
    if person_type not in ("supplier", "customer") or not person_id:
        return error("Choose a supplier or customer record.")

    enabled_modules = _enabled_module_catalog()
    connection_record = None
    if person_type == "supplier":
        from ..models.core.suppliers import Supplier as CoreSupplier
        try:
            supplier_id = int(person_id)
        except ValueError:
            return error("Supplier not found.", 404)
        supplier = CoreSupplier.query.filter_by(
            id=supplier_id,
            organization_id=organization.id,
        ).first()
        if not supplier:
            return error("Supplier not found in this organization.", 404)
        if supplier.user_id or supplier.connection_id:
            return error("This supplier already has an account or mobile connection.", 409)
        module_ids = supplier.module_ids or ([supplier.module_id] if supplier.module_id else [])
        if module_ids:
            associated_ids = {str(module_id) for module_id in module_ids}
            module = next(
                (item for item in enabled_modules if str(item["database_id"]) in associated_ids),
                None,
            )
        else:
            module = enabled_modules[0] if enabled_modules else None
        if not module:
            return error("No active module is available for this organization.", 403)
        if (supplier.status or "").casefold() != "active":
            return error("Only an active supplier can receive a mobile connection.", 409)
        module_id = module["database_id"]
        connection_record = supplier
    else:
        if customer_type != "tenant":
            return error("Only tenant customer records are currently supported.", 403)
        module_id = CUSTOMER_TYPE_MODULE[customer_type]["module_id"]
        if module_id not in {item["id"] for item in enabled_modules}:
            return error("This customer type is not enabled for the organization.", 403)

        from ..models.modules.property.tenants import Tenant
        try:
            customer_id = int(person_id)
        except (TypeError, ValueError):
            return error("Customer not found.", 404)
        customer = Tenant.query.filter_by(
            id=customer_id,
            organization_id=organization.id,
        ).first()
        if not customer:
            return error("Customer not found in this organization.", 404)
        if (customer.status or "").casefold() != "active":
            return error("Only an active tenant can receive a mobile connection.", 409)
        if customer.user_id or customer.connection_id:
            return error("This customer already has an account or mobile connection.", 409)
        module = next(
            item for item in enabled_modules
            if item["id"] == CUSTOMER_TYPE_MODULE[customer_type]["module_id"]
        )
        module_id = module["database_id"]
        connection_record = customer

    from ..models.core.business_connections import BusinessConnection, ConnectionStatus
    connection = BusinessConnection(
        organization_id=organization.id,
        user_id=None,
        module_id=module_id,
        relationship_type="tenant" if person_type == "customer" else "supplier",
        status=ConnectionStatus.PENDING,
    )
    try:
        db.session.add(connection)
        db.session.flush()
        connection_record.connection_id = connection.id
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return error("This record already has a pending or active mobile connection.", 409)
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Business connection creation failed.")
        return error("Unable to save the business connection.", 500)

    connection_data = {
        "id": connection.id,
        "person_type": person_type,
        "person_id": person_id,
        "module_id": module_id,
        "status": getattr(connection.status, "value", connection.status),
        "invitation_code_status": "not_generated",
    }
    return success(
        connection_data,
        "Business connection saved. No login account or invitation code was created or sent.",
    )


@users_bp.route("/person-form/<person_type>", methods=["GET"])
@require_permission("admin.manage_users")
def api_person_form(person_type):
    """STUB — generic field schema in place of the project's real
    Employee/Customer/Supplier form (see module docstring). For
    person_type=employee this now mirrors the fields your actual People
    form collects for the PERSON side only (name/phone/email/organization
    role/employment type) — Domain/Module/Role/Operating-Unit/Reports-To
    are deliberately NOT here, because the Access step's scope-first tree
    now owns module/role/scope assignment; duplicating it on this form
    would let the two disagree. Compensation fields from that form are
    likewise out of scope for this page — they belong to the payroll/
    People page, not the login-account wizard."""
    common = [
        {"name": "name", "label": "Full name", "type": "text", "required": True},
        {"name": "phone", "label": "Phone", "type": "tel", "required": False},
        {"name": "email", "label": "Email", "type": "email", "required": False},
    ]
    if person_type == "employee":
        return success(common + [
            {"name": "organization_role", "label": "Organization role", "type": "select", "required": False, "options": ORGANIZATION_ROLES},
            {"name": "employment_type", "label": "Employment type", "type": "select", "required": False, "options": EMPLOYMENT_TYPES},
        ])
    if person_type == "tenant":
        return success(common + [{"name": "unit_ref", "label": "Unit", "type": "text", "required": False}])
    if person_type == "supplier":
        return success(common + [{"name": "supplier_type", "label": "Supplier type", "type": "text", "required": False}])
    if person_type in ("retail_customer", "guest"):
        return success(common)
    return error("Unknown person type.")


# ---------------------------------------------------------------------------
# ROLES / PERMISSIONS CATALOG
# ---------------------------------------------------------------------------

@users_bp.route("/roles", methods=["GET"])
@require_permission("admin.manage_roles")
def api_roles():
    module_id = request.args.get("module_id")
    modules = _enabled_module_catalog()
    enabled_database_ids = {module["database_id"] for module in modules}
    organization = _organization_context()
    query = CoreRole.query.filter(
        or_(
            CoreRole.organization_id.is_(None),
            CoreRole.organization_id == organization.id,
        ),
        CoreRole.status == RoleStatus.ACTIVE,
    )
    roles = query.order_by(CoreRole.name).all()
    system_roles = [role for role in roles if role.module_id is None and role.organization_id is None]
    module_roles = [
        role for role in roles
        if role.module_id in enabled_database_ids
    ]
    if module_id:
        selected_module = next((item for item in modules if item["id"] == module_id), None)
        module_roles = [
            role for role in module_roles
            if selected_module and role.module_id == selected_module["database_id"]
        ]
    return success({
        "system_roles": [serialize_role(role) for role in system_roles],
        "module_roles_by_module": {
            module["id"]: {
                "module_name": module["name"],
                "roles": [
                    serialize_role(role) for role in module_roles
                    if role.module_id == module["database_id"]
                ],
            }
            for module in modules if not module_id or module_id == module["id"]
        },
        "custom_roles": [
            serialize_role(role) for role in roles
            if role.organization_id == organization.id
        ],
    })


@users_bp.route("/roles", methods=["POST"])
@require_permission("admin.manage_roles")
def api_create_custom_role():
    payload = request.get_json(silent=True) or {}
    name = (payload.get("name") or "").strip()
    if not name:
        return error("Role name is required.")
    module_id = payload.get("module_id")
    permission_codes = payload.get("permission_codes") or []
    module = next(
        (item for item in _enabled_module_catalog() if item["id"] == module_id),
        None,
    ) if module_id else None
    if module_id and module is None:
        return error("Choose a business module enabled for this organization.")
    valid_permissions = {
        permission.code: permission
        for permission in CorePermission.query.filter(
            CorePermission.code.in_(permission_codes)
        ).all()
    } if permission_codes else {}
    invalid = [code for code in permission_codes if code not in valid_permissions]
    if invalid:
        return error(f"Unknown permission code(s): {', '.join(invalid)}.")
    if module and any(
        permission.module_id not in (None, module["database_id"])
        for permission in valid_permissions.values()
    ):
        return error("Custom role permissions must be system-wide or belong to its selected module.")
    organization = _organization_context()
    role = CoreRole(
        code=f"custom.{uuid.uuid4().hex[:12]}",
        name=name,
        description=(payload.get("description") or "").strip() or None,
        module_id=module["database_id"] if module else None,
        organization_id=organization.id,
        is_system=False,
        status=RoleStatus.ACTIVE,
        permissions=list(valid_permissions.values()),
    )
    db.session.add(role)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to create organization role.")
        return error("Unable to create the role.", 500)
    return success(serialize_role(role), "Custom role created.")


@users_bp.route("/roles/<role_id>/permission-catalog", methods=["GET"])
@require_permission("admin.manage_permissions")
def api_role_permission_catalog(role_id):
    """Powers the role-override dialog: the role's baseline permissions
    plus every other permission in its scope (system permissions for a
    system role, that module's permissions for a module role)."""
    role = get_role(role_id)
    if not role:
        return error("Role not found.", 404)
    module_id = _static_module_id(role.module_id)
    baseline = [permission.code for permission in role.permissions]
    catalog = permissions_for_scope(module_id)
    return success({
        "role": serialize_role(role),
        "baseline_codes": baseline,
        "catalog": [serialize_permission(p) for p in catalog],
    })


@users_bp.route("/permissions", methods=["GET"])
@require_permission("admin.manage_permissions")
def api_permissions():
    modules = _enabled_module_catalog()
    module_ids = {module["database_id"]: module for module in modules}
    permissions = CorePermission.query.order_by(
        CorePermission.category, CorePermission.name
    ).all()
    return success({
        "system_permissions": [serialize_permission(p) for p in permissions if p.module_id is None],
        "module_permissions_by_module": {
            module["id"]: {
                "module_name": module["name"],
                "permissions": [
                    serialize_permission(permission) for permission in permissions
                    if permission.module_id == database_id
                ],
            }
            for database_id, module in module_ids.items()
        },
    })


# ---------------------------------------------------------------------------
# SCOPES — drives the "specific scope" modal
# ---------------------------------------------------------------------------

@users_bp.route("/scopes/<module_id>", methods=["GET"])
@require_permission("admin.manage_roles")
def api_scopes_for_module(module_id):
    module = next((item for item in _enabled_module_catalog() if item["id"] == module_id), None)
    if not module:
        return error("Module not found.", 404)
    resource_label = module["resource_label"]
    return success({
        "resource_label": resource_label, "resource_type": module["resource_type"],
        "resources": resources_for_module(module_id),
    })


@users_bp.route("/access/<employee_id>/modules-in-use", methods=["GET"])
@require_permission("admin.manage_roles")
def api_modules_in_use(employee_id):
    """For an EXISTING employee, the scope modal defaults to just these —
    falling back to all enabled modules if the employee has none yet so
    the admin is never stuck unable to add a first module role."""
    if not get_employee(employee_id):
        return error("Employee not found.", 404)
    in_use = modules_in_use_by_employee(employee_id)
    available_modules = _enabled_module_catalog()
    available_ids = {module["id"] for module in available_modules}
    filtered_in_use = [module for module in in_use if module["id"] in available_ids]
    return success({
        "modules_in_use": [m for m in available_modules if m["id"] in {item["id"] for item in filtered_in_use}],
        "all_modules": available_modules,
        "fallback_to_all": len(filtered_in_use) == 0,
    })


# ---------------------------------------------------------------------------
# LIVE ACCESS MANAGEMENT FOR AN EXISTING EMPLOYEE
# (the wizard uses _apply_role_assignments directly at creation time; these
# routes let the same tree UI edit an existing employee's access live,
# one role-context or override set at a time, per spec section 18)
# ---------------------------------------------------------------------------

@users_bp.route("/access/<employee_id>", methods=["GET"])
@require_permission("admin.manage_roles")
def api_get_employee_access(employee_id):
    if not get_employee(employee_id):
        return error("Employee not found.", 404)
    return success({"summary": get_effective_access(employee_id), "tree": get_access_tree_state(employee_id)})


@users_bp.route("/access/<employee_id>/role-context", methods=["POST"])
@require_permission("admin.manage_roles")
def api_add_role_context(employee_id):
    """Adds (or ensures) one role, in one context (ORG / whole-module /
    one branch). Checking the same role under a second branch calls this
    again and it attaches an additional RoleScope to the SAME EmployeeRole
    — never a duplicate EmployeeRole row."""
    if not get_employee(employee_id):
        return error("Employee not found.", 404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error("Submit role details as a JSON object.")
    err = _apply_role_assignments(employee_id, [{
        "role_id": payload.get("role_id"),
        "contexts": [{"scope_key": payload.get("scope_key", "ORG"), "module_id": payload.get("module_id"),
                      "branch_id": payload.get("branch_id"), "granted": [], "denied": []}],
    }])
    if err:
        db.session.rollback()
        return error(err)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save the employee role assignment.")
        return error("Unable to save the role assignment.", 500)
    return success(get_access_tree_state(employee_id), "Role assignment updated.")


@users_bp.route("/access/<employee_id>/role-context/remove", methods=["POST"])
@require_permission("admin.manage_roles")
def api_remove_role_context(employee_id):
    """Removes one context. If it was the role's only context, the
    EmployeeRole itself (and any global overrides on it) is removed too."""
    employee = _employee_model(employee_id)
    if not employee:
        return error("Employee not found.", 404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error("Submit scope details as a JSON object.")
    try:
        role_id = int(payload.get("role_id"))
    except (TypeError, ValueError):
        return error("Choose a valid role.")
    assignment = CoreEmployeeRole.query.filter_by(
        organization_id=employee.organization_id,
        employee_id=employee.id,
        role_id=role_id,
    ).first()
    if assignment is None or assignment.role is None:
        return error("That role is not assigned to this employee.")

    role = assignment.role
    scope_key = payload.get("scope_key", "ORG")
    if role.module_id is None:
        db.session.delete(assignment)
    else:
        module = next(
            (item for item in _enabled_module_catalog()
             if item["database_id"] == role.module_id),
            None,
        )
        if module is None:
            return error("The role's business module is unavailable.", 404)
        if scope_key == "ORG":
            scope_type, scope_id = "organization", None
        elif scope_key == "MODULE":
            scope_type, scope_id = "module", None
        elif scope_key == "BRANCH":
            try:
                scope_id = int(payload.get("branch_id"))
            except (TypeError, ValueError):
                return error("Choose a valid scope.")
            if not any(
                item["id"] == scope_id
                for item in resources_for_module(module["id"])
            ):
                return error("The selected scope is unavailable in this organization.", 404)
            scope_type = module["resource_type"]
        else:
            return error("Choose a valid scope.")

        target = CoreRoleScope.query.filter_by(
            organization_id=employee.organization_id,
            employee_role_id=assignment.id,
            module_id=role.module_id,
            scope_type=scope_type,
            scope_id=scope_id,
        ).first()
        if target is None:
            return error("That scope was not found on this role assignment.")
        assignment.scopes.remove(target)
        if not assignment.scopes:
            db.session.delete(assignment)
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to remove the employee role scope.")
        return error("Unable to remove the role scope.", 500)
    return success(get_access_tree_state(employee_id), "Role scope removed.")


@users_bp.route("/access/<employee_id>/overrides", methods=["POST"])
@require_permission("admin.manage_permissions")
def api_set_overrides(employee_id):
    """Saves the permission-override dialog for one role in one context —
    body: { role_id, scope_key, module_id, branch_id, granted: [...], denied: [...] }"""
    employee = _employee_model(employee_id)
    if not employee:
        return error("Employee not found.", 404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return error("Submit permission details as a JSON object.")
    try:
        role_id = int(payload.get("role_id"))
    except (TypeError, ValueError):
        return error("Choose a valid role.")
    assignment = CoreEmployeeRole.query.filter_by(
        organization_id=employee.organization_id,
        employee_id=employee.id,
        role_id=role_id,
    ).first()
    if assignment is None or assignment.role is None:
        return error("Assign this role before customizing its permissions.")

    role = assignment.role
    scope_key = payload.get("scope_key", "ORG")
    scope = None
    if role.module_id is None:
        role_scope_id = None  # system role: always a true global override
    else:
        module = next(
            (item for item in _enabled_module_catalog()
             if item["database_id"] == role.module_id),
            None,
        )
        if module is None:
            return error("The role's business module is unavailable.", 404)
        if scope_key == "ORG":
            scope_type, scope_id = "organization", None
        elif scope_key == "MODULE":
            scope_type, scope_id = "module", None
        elif scope_key == "BRANCH":
            try:
                scope_id = int(payload.get("branch_id"))
            except (TypeError, ValueError):
                return error("Choose a valid scope.")
            if not any(
                item["id"] == scope_id
                for item in resources_for_module(module["id"])
            ):
                return error("The selected scope is unavailable in this organization.", 404)
            scope_type = module["resource_type"]
        else:
            return error("Choose a valid scope.")
        scope = CoreRoleScope.query.filter_by(
            organization_id=employee.organization_id,
            employee_role_id=assignment.id,
            module_id=role.module_id,
            scope_type=scope_type,
            scope_id=scope_id,
        ).first()
        if scope is None:
            return error("That scope was not found on this role assignment.")
        role_scope_id = scope.id

    granted = payload.get("granted", [])
    denied = payload.get("denied", [])
    if (
        not isinstance(granted, list)
        or not isinstance(denied, list)
        or not all(isinstance(code, str) for code in granted + denied)
    ):
        return error("Permission grants and denials must be lists of permission codes.")
    message = _replace_permission_overrides(assignment, scope, granted, denied)
    if message:
        return error(message)

    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to save employee permission overrides.")
        return error("Unable to save permission overrides.", 500)
    return success(get_access_tree_state(employee_id), "Permissions updated.")


# ---------------------------------------------------------------------------
# BUSINESS CONNECTIONS (unchanged from v1)
# ---------------------------------------------------------------------------

@users_bp.route("/<user_id>/connection", methods=["GET"])
@require_permission("admin.manage_users")
def api_get_connection(user_id):
    u = _user_by_id(user_id)
    if not u:
        return error("User not found.", 404)
    connection = next(iter(u.business_connections), None)
    if not connection:
        return success(None)
    return success({
        "id": connection.id,
        "module_id": connection.module_id,
        "relationship_type": connection.relationship_type,
        "status": getattr(connection.status, "value", connection.status),
        "connected_at": connection.created_at.isoformat() if connection.created_at else None,
    })


@users_bp.route("/invite", methods=["POST"])
@require_permission("admin.manage_users")
def api_invite_customer_or_supplier():
    return api_stage_mobile_connection()


# ---------------------------------------------------------------------------
# BLUEPRINT REGISTRATION
#   from .users import users_bp
#   app.register_blueprint(users_bp)
# ---------------------------------------------------------------------------
