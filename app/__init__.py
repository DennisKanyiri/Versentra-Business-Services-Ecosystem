from flask import Flask, session
import os
from datetime import timedelta
from pathlib import Path
from sqlalchemy import text
from flask_migrate import Migrate, stamp as migrate_stamp
import click

from app.models import db
###############################
from app.models.core.modules import Module, ModuleStatus
from app.models.core.roles import Role, RoleStatus
from app.models.core.permissions import Permission
from app.models.core.users import AccountStatus, User
from app.models.core.user_preferences import UserPreference
from app.models.core.user_preference_schema import migrate_user_preferences_schema
from app.models.modules.property.schema import migrate_property_schema
from app.models.modules.construction.schema import migrate_construction_schema
from app.models.core.employee_schema import migrate_employee_schema
from app.models.core.supplier_schema import migrate_supplier_schema
from app.models.mobile_schema import migrate_mobile_schema
from app.models.core.integrations_schema import migrate_integrations_schema
##############################
from app.routes.real_estate import real_estate_bp
from app.routes.home import home_bp
from app.routes.dashboard import dashboard_bp
from app.routes.analytics import analytics_bp
from app.routes.billing import billing_bp
from app.routes.workspace_modules import workspace_modules_bp
from app.routes.setup import setup_bp
from app.routes.finance import finance_bp
from app.routes.calendar import calendar_bp
from app.routes.reports import reports_bp
from app.routes.employees import employees_bp
from app.routes.construction import construction_bp
from app.routes.retail import retail_bp
from app.routes.people import people_bp
from app.routes.users import users_bp, sync_builtin_role_permissions
from app.routes.suppliers import suppliers_bp
from app.routes.customers import customers_bp
from app.routes.mobile_api import mobile_api_bp
from app.routes.integrations import init_integrations
from app.routes.config import load_app_config
from app.security.workspace_permissions import (
    current_workspace_user,
    has_workspace_permission,
    is_initial_workspace_owner,
    workspace_permission_codes,
)
from app.security.request_origin import enforce_browser_request_origin
#from app.routes.tenants import tenants_bp


_LEGACY_PROPERTY_INDEXES = frozenset({
    "uq_properties_public_id_migration",
    "uq_property_tenants_public_id_migration",
    "uq_property_tenants_invitation_code_migration",
    "uq_property_tenant_org_number_migration",
})


def _include_migration_object(obj, name, object_type, reflected, compare_to):
    """Ignore only redundant indexes created by the pre-Alembic upgrader."""
    if (
        object_type == "index"
        and reflected
        and compare_to is None
        and name in _LEGACY_PROPERTY_INDEXES
    ):
        return False
    return True

def _prepare_upload_storage(app):
    """Point public property images at the configured persistent data disk."""
    if app.config.get("UOMS_SKIP_UPLOAD_STORAGE_SETUP"):
        return
    configured_root = app.config.get("UOMS_UPLOAD_ROOT", "").strip()
    if not configured_root:
        if app.config.get("UOMS_ENV") == "production":
            raise RuntimeError("UOMS_UPLOAD_ROOT must point to persistent upload storage in production.")
        return
    if app.config.get("UOMS_ENV") == "production" and not os.path.isabs(configured_root):
        raise RuntimeError("UOMS_UPLOAD_ROOT must be an absolute path in production.")

    persistent_root = Path(configured_root).resolve()
    property_uploads = persistent_root / "real_estate" / "uploads"
    property_uploads.mkdir(parents=True, exist_ok=True)
    static_uploads = Path(app.root_path) / "static" / "real_estate" / "uploads"
    static_uploads.parent.mkdir(parents=True, exist_ok=True)

    if static_uploads.is_symlink():
        if static_uploads.resolve() != property_uploads:
            raise RuntimeError("The property upload symlink does not match UOMS_UPLOAD_ROOT.")
    elif static_uploads.exists():
        if any(static_uploads.iterdir()):
            raise RuntimeError(
                "Property uploads already exist in the source tree. Copy them to "
                "UOMS_UPLOAD_ROOT/real_estate/uploads before enabling persistent storage."
            )
        try:
            static_uploads.rmdir()
        except FileNotFoundError:
            pass
    if not static_uploads.is_symlink():
        try:
            static_uploads.symlink_to(property_uploads, target_is_directory=True)
        except FileExistsError:
            # Gunicorn workers can perform this check at the same time.
            if not static_uploads.is_symlink() or static_uploads.resolve() != property_uploads:
                raise


def initialize_database(app):
    """Run the pre-Alembic compatibility setup and idempotently seed data.

    Use only for local legacy setup. The guarded production baseline invokes
    the schema-only helper below so existing reference data is not reseeded.
    Normal schema changes must use versioned Alembic revisions.
    """
    upgrade_legacy_schema(app)
    seed_reference_data(app)


def upgrade_legacy_schema(app):
    """Apply only the old additive schema helpers, without changing app data."""
    with app.app_context():
        db.create_all()
        migrate_property_schema()
        migrate_construction_schema()
        migrate_employee_schema()
        migrate_supplier_schema()
        migrate_user_preferences_schema()
        migrate_mobile_schema()
        migrate_integrations_schema()

def seed_reference_data(app):
    """Idempotently seed reference data after Alembic has created the schema."""
    #####################################################################################
    modules = [
        ("Property Management", "Manage properties, tenants, leases, rent collection, and maintenance.", ModuleStatus.ACTIVE),
        ("Retail & Commerce", "Manage retail branches, inventory, sales, customers, and staff.", ModuleStatus.ACTIVE),
        ("Construction", "Manage projects, contractors, materials, budgets, and site activities.", ModuleStatus.ACTIVE),
        #("Hospitality", "Manage hotels, bookings, guests, rooms, and related services.", ModuleStatus.DISABLED),
        #("Agriculture", "Manage crops, livestock, farm activities, equipment, and production.", ModuleStatus.DISABLED),
        #("Manufacturing", "Manage production, raw materials, work orders, and quality control.", ModuleStatus.DISABLED),
        #("Warehousing", "Manage warehouse operations, stock movement, and storage locations.", ModuleStatus.DISABLED),
        #("Fleet & Transport", "Manage vehicles, drivers, fuel, routes, and maintenance schedules.", ModuleStatus.DISABLED),
        #("Healthcare", "Manage patients, appointments, medical records, and billing.", ModuleStatus.DISABLED),
        #("Education", "Manage students, courses, staff, attendance, and assessments.", ModuleStatus.DISABLED),
        #("Equipment & Assets", "Track equipment, maintenance, depreciation, and asset allocation.", ModuleStatus.DISABLED),
        #("Projects & Contracts", "Manage projects, contracts, milestones, tasks, and documentation.", ModuleStatus.DISABLED),
    ]

    with app.app_context():
        for name, description, status in modules:
            module = Module.query.filter_by(name=name).first()
            if module is None:
                db.session.add(Module(name=name, description=description, status=status))
            else:
                module.description = description
                module.status = status

        db.session.commit()

    print("Modules populated successfully.")

    # ============================================================
    # SYSTEM ROLES
    # ============================================================

    system_roles = [
        (
            "owner",
            "Owner",
            "Has full control over the organization, including users, "
            "modules, billing, and settings.",
        ),
        (
            "administrator",
            "Administrator",
            "Manages users, roles, system configuration, and organizational settings.",
        ),
        (
            "manager",
            "Manager",
            "Oversees daily operations and manages staff and business activities.",
        ),
        (
            "supervisor",
            "Supervisor",
            "Supervises teams and monitors assigned operational activities.",
        ),
        (
            "staff",
            "Staff",
            "Performs assigned day-to-day operational tasks.",
        ),
        (
            "operator",
            "Operator",
            "Operates specific business modules such as POS, Agriculture, or Fleet.",
        ),
        (
            "accountant",
            "Accountant",
            "Manages financial records, payments, invoices, and accounting reports.",
        ),
        (
            "auditor",
            "Auditor",
            "Reviews transactions, activities, and compliance for auditing purposes.",
        ),
        (
            "customer_support",
            "Customer Support",
            "Handles customer inquiries, support requests, and issue resolution.",
        ),
        (
            "viewer",
            "Viewer",
            "Has read-only access to authorized information.",
        ),
    ]

    # ============================================================
    # MODULE ROLES
    # ============================================================

    module_roles = {
        "Property Management": [
            (
                "property.property_manager",
                "Property Manager",
                "Manages properties, tenants, leases, rent collection, and maintenance.",
            ),
            (
                "property.caretaker",
                "Caretaker",
                "Handles day-to-day property operations and tenant support.",
            ),
            (
                "property.leasing_officer",
                "Leasing Officer",
                "Handles property marketing, applications, leasing, and tenant onboarding.",
            ),
            (
                "property.maintenance_officer",
                "Maintenance Officer",
                "Manages maintenance requests, work orders, and property repairs.",
            ),
            (
                "property.security_officer",
                "Security Officer",
                "Handles property security and access-related activities.",
            ),
            (
                "property.cleaner",
                "Cleaner",
                "Performs cleaning and related property service activities.",
            ),
        ],

        "Retail & Commerce": [
            (
                "retail.branch_manager",
                "Branch Manager",
                "Manages branch operations, staff, sales, inventory, and performance.",
            ),
            (
                "retail.cashier",
                "Cashier",
                "Handles point-of-sale transactions, payments, and receipts.",
            ),
            (
                "retail.salesperson",
                "Salesperson",
                "Handles customer sales and product-related activities.",
            ),
            (
                "retail.stock_controller",
                "Stock Controller",
                "Monitors inventory levels, stock movements, and adjustments.",
            ),
            (
                "retail.storekeeper",
                "Storekeeper",
                "Manages physical stock storage, receiving, issuing, and organization.",
            ),
        ],

        "Construction": [
            (
                "construction.project_manager",
                "Project Manager",
                "Manages construction projects, budgets, contractors, and progress.",
            ),
            (
                "construction.site_engineer",
                "Site Engineer",
                "Manages technical site activities, engineering work, and compliance.",
            ),
            (
                "construction.foreman",
                "Foreman",
                "Supervises workers and day-to-day construction site activities.",
            ),
            (
                "construction.mason",
                "Mason",
                "Performs masonry and related construction work.",
            ),
            (
                "construction.electrician",
                "Electrician",
                "Performs electrical installation and maintenance work.",
            ),
            (
                "construction.plumber",
                "Plumber",
                "Performs plumbing installation and maintenance work.",
            ),
            (
                "construction.general_worker",
                "General Worker",
                "Performs general construction support activities.",
            ),
        ],

        "Hospitality": [
            (
                "hospitality.general_manager",
                "General Manager",
                "Manages overall hospitality operations, staff, services, and performance.",
            ),
            (
                "hospitality.receptionist",
                "Receptionist",
                "Handles reservations, check-in, check-out, and guest support.",
            ),
            (
                "hospitality.chef",
                "Chef",
                "Manages food preparation, kitchen activities, and related operations.",
            ),
            (
                "hospitality.waiter",
                "Waiter",
                "Handles guest service, orders, and dining-related activities.",
            ),
            (
                "hospitality.housekeeper",
                "Housekeeper",
                "Manages housekeeping and room/service-area cleanliness.",
            ),
            (
                "hospitality.security",
                "Security",
                "Handles security and access control within the hospitality property.",
            ),
        ],
    }

    with app.app_context():
        # --------------------------------------------------------
        # System roles
        # --------------------------------------------------------
        for code, name, description in system_roles:
            role = Role.query.filter_by(code=code).first()

            if not role:
                db.session.add(
                    Role(
                        code=code,
                        name=name,
                        description=description,
                        status=RoleStatus.ACTIVE,
                        module_id=None,
                        organization_id=None,
                        is_system=True,
                    )
                )
            elif code == "owner" and (
                role.module_id is not None
                or role.organization_id is not None
                or not role.is_system
                or role.status != RoleStatus.ACTIVE
            ):
                # Role codes are globally unique, so a malformed legacy
                # `owner` row would otherwise prevent creation of the
                # canonical global owner role and make workspace signup fail.
                role.name = name
                role.description = description
                role.status = RoleStatus.ACTIVE
                role.module_id = None
                role.organization_id = None
                role.is_system = True

        # --------------------------------------------------------
        # Module roles
        # --------------------------------------------------------
        for module_name, module_role_list in module_roles.items():
            module = Module.query.filter_by(name=module_name).first()

            if not module:
                print(
                    f"Warning: module '{module_name}' was not found. "
                    f"Skipping its roles."
                )
                continue

            for code, name, description in module_role_list:

                role = Role.query.filter_by(code=code).first()

                if not role:
                    db.session.add(
                        Role(
                            code=code,
                            name=name,
                            description=description,
                            status=RoleStatus.ACTIVE,
                            module_id=module.id,
                            organization_id=None,
                            is_system=True,
                        )
                    )

        db.session.commit()

    print("Roles populated successfully.")

    permissions = [

        # =========================================================
        # SYSTEM / DASHBOARD
        # module_name = None
        # =========================================================

        (
            "dashboard.view",
            "View Dashboard",
            "View the organization's dashboard.",
            "Dashboard",
            "view",
            None,
        ),

        (
            "calendar.view",
            "View Calendar",
            "View organization calendar activities.",
            "Calendar",
            "view",
            None,
        ),

        (
            "calendar.create",
            "Create Calendar Activities",
            "Create organization calendar activities.",
            "Calendar",
            "create",
            None,
        ),

        (
            "calendar.edit",
            "Edit Calendar Activities",
            "Edit organization calendar activities.",
            "Calendar",
            "edit",
            None,
        ),

        (
            "calendar.delete",
            "Delete Calendar Activities",
            "Delete organization calendar activities.",
            "Calendar",
            "delete",
            None,
        ),

        (
            "analytics.view",
            "View Analytics",
            "View business analytics and performance information.",
            "Analytics",
            "view",
            None,
        ),

        (
            "people.view",
            "View People",
            "View employees, users, suppliers, and customers.",
            "People",
            "view",
            None,
        ),

        (
            "people.create",
            "Add People",
            "Add people to the organization.",
            "People",
            "create",
            None,
        ),

        (
            "people.edit",
            "Edit People",
            "Edit people information.",
            "People",
            "edit",
            None,
        ),

        (
            "people.delete",
            "Delete People",
            "Remove people records.",
            "People",
            "delete",
            None,
        ),

        (
            "people.invite",
            "Invite People",
            "Invite people to join the organization.",
            "People",
            "invite",
            None,
        ),

        (
            "people.assign_role",
            "Assign Roles",
            "Assign roles to employees.",
            "People",
            "assign_role",
            None,
        ),

        (
            "people.manage_permissions",
            "Manage Permissions",
            "Manage role and employee permissions.",
            "People",
            "manage_permissions",
            None,
        ),

        # =========================================================
        # FINANCE
        # =========================================================

        (
            "finance.view",
            "View Finance",
            "View financial information.",
            "Finance",
            "view",
            None,
        ),

        (
            "finance.create",
            "Create Financial Records",
            "Create financial transactions and records.",
            "Finance",
            "create",
            None,
        ),

        (
            "finance.edit",
            "Edit Financial Records",
            "Edit financial records.",
            "Finance",
            "edit",
            None,
        ),

        (
            "finance.delete",
            "Delete Financial Records",
            "Delete financial records.",
            "Finance",
            "delete",
            None,
        ),

        (
            "finance.approve",
            "Approve Financial Transactions",
            "Approve financial transactions.",
            "Finance",
            "approve",
            None,
        ),

        (
            "finance.refund",
            "Process Refunds",
            "Process refunds and financial reversals.",
            "Finance",
            "refund",
            None,
        ),

        (
            "finance.reconcile",
            "Reconcile Finance",
            "Reconcile financial transactions.",
            "Finance",
            "reconcile",
            None,
        ),

        (
            "finance.export",
            "Export Financial Data",
            "Export financial records.",
            "Finance",
            "export",
            None,
        ),

        # =========================================================
        # CUSTOMERS
        # =========================================================

        (
            "customers.view",
            "View Customers",
            "View customer information.",
            "Customers",
            "view",
            None,
        ),

        (
            "customers.create",
            "Create Customers",
            "Register customers.",
            "Customers",
            "create",
            None,
        ),

        (
            "customers.edit",
            "Edit Customers",
            "Edit customer information.",
            "Customers",
            "edit",
            None,
        ),

        (
            "customers.delete",
            "Delete Customers",
            "Delete customer records.",
            "Customers",
            "delete",
            None,
        ),

        (
            "customers.export",
            "Export Customers",
            "Export customer information.",
            "Customers",
            "export",
            None,
        ),

        # =========================================================
        # COMMUNICATION
        # =========================================================

        (
            "messages.view",
            "View Messages",
            "View organization messages.",
            "Communication",
            "view",
            None,
        ),

        (
            "messages.send",
            "Send Messages",
            "Send messages to customers, employees, and other contacts.",
            "Communication",
            "send",
            None,
        ),

        (
            "notifications.view",
            "View Notifications",
            "View organization notifications.",
            "Communication",
            "view",
            None,
        ),

        (
            "notifications.send",
            "Send Notifications",
            "Send notifications to authorized recipients.",
            "Communication",
            "send",
            None,
        ),

        # =========================================================
        # REPORTS
        # =========================================================

        (
            "reports.view",
            "View Reports",
            "View organizational reports.",
            "Reports",
            "view",
            None,
        ),

        (
            "reports.create",
            "Create Reports",
            "Generate organizational reports.",
            "Reports",
            "create",
            None,
        ),

        (
            "reports.export",
            "Export Reports",
            "Export reports.",
            "Reports",
            "export",
            None,
        ),

        # =========================================================
        # DOCUMENTS
        # =========================================================

        (
            "documents.view",
            "View Documents",
            "View organizational documents.",
            "Documents",
            "view",
            None,
        ),

        (
            "documents.create",
            "Create Documents",
            "Create documents.",
            "Documents",
            "create",
            None,
        ),

        (
            "documents.edit",
            "Edit Documents",
            "Edit documents.",
            "Documents",
            "edit",
            None,
        ),

        (
            "documents.delete",
            "Delete Documents",
            "Delete documents.",
            "Documents",
            "delete",
            None,
        ),

        (
            "documents.download",
            "Download Documents",
            "Download documents.",
            "Documents",
            "download",
            None,
        ),

        (
            "documents.share",
            "Share Documents",
            "Share documents with authorized users.",
            "Documents",
            "share",
            None,
        ),

        # =========================================================
        # SETTINGS
        # =========================================================

        (
            "settings.view",
            "View Settings",
            "View organization settings.",
            "Settings",
            "view",
            None,
        ),

        (
            "settings.edit",
            "Edit Settings",
            "Modify organization settings.",
            "Settings",
            "edit",
            None,
        ),

        (
            "settings.modules",
            "Manage Modules",
            "Enable or disable organization modules.",
            "Settings",
            "modules",
            None,
        ),

        (
            "settings.integrations",
            "Manage Integrations",
            "Manage external service integrations.",
            "Settings",
            "integrations",
            None,
        ),

        # =========================================================
        # ADMINISTRATION
        # =========================================================

        (
            "admin.manage_users",
            "Manage Users",
            "Manage UOMS user accounts.",
            "Administration",
            "manage_users",
            None,
        ),

        (
            "admin.manage_roles",
            "Manage Roles",
            "Create, edit, and manage roles.",
            "Administration",
            "manage_roles",
            None,
        ),

        (
            "admin.manage_permissions",
            "Manage Permissions",
            "Assign and manage permissions.",
            "Administration",
            "manage_permissions",
            None,
        ),

        (
            "admin.audit_logs",
            "View Audit Logs",
            "View system and organizational audit logs.",
            "Administration",
            "audit_logs",
            None,
        ),


        # =========================================================
        # PROPERTY MANAGEMENT
        # module_name = "Property Management"
        # =========================================================

        (
            "property.view",
            "View Property Management",
            "Access the Property Management module.",
            "Property Management",
            "view",
            "Property Management",
        ),

        (
            "property.properties.view",
            "View Properties",
            "View properties managed by the organization.",
            "Property Management",
            "view",
            "Property Management",
        ),

        (
            "property.properties.create",
            "Create Properties",
            "Add properties to the organization.",
            "Property Management",
            "create",
            "Property Management",
        ),

        (
            "property.properties.edit",
            "Edit Properties",
            "Modify property information.",
            "Property Management",
            "edit",
            "Property Management",
        ),

        (
            "property.properties.delete",
            "Delete Properties",
            "Remove properties from the organization.",
            "Property Management",
            "delete",
            "Property Management",
        ),

        (
            "property.units.view",
            "View Property Units",
            "View units within properties.",
            "Property Management",
            "view",
            "Property Management",
        ),

        (
            "property.units.manage",
            "Manage Property Units",
            "Create, edit, and manage property units.",
            "Property Management",
            "manage",
            "Property Management",
        ),

        (
            "property.tenants.view",
            "View Tenants",
            "View tenant information.",
            "Property Management",
            "view",
            "Property Management",
        ),

        (
            "property.tenants.create",
            "Add Tenants",
            "Register tenants.",
            "Property Management",
            "create",
            "Property Management",
        ),

        (
            "property.tenants.edit",
            "Edit Tenants",
            "Edit tenant information.",
            "Property Management",
            "edit",
            "Property Management",
        ),

        (
            "property.leases.view",
            "View Leases",
            "View property leases.",
            "Property Management",
            "view",
            "Property Management",
        ),

        (
            "property.leases.create",
            "Create Leases",
            "Create property leases.",
            "Property Management",
            "create",
            "Property Management",
        ),

        (
            "property.leases.edit",
            "Edit Leases",
            "Modify lease information.",
            "Property Management",
            "edit",
            "Property Management",
        ),

        (
            "property.leases.terminate",
            "Terminate Leases",
            "Terminate active property leases.",
            "Property Management",
            "terminate",
            "Property Management",
        ),

        (
            "property.rent.view",
            "View Rent",
            "View rent information and balances.",
            "Property Management",
            "view",
            "Property Management",
        ),

        (
            "property.rent.collect",
            "Collect Rent",
            "Record and process rent payments.",
            "Property Management",
            "collect",
            "Property Management",
        ),

        (
            "property.rent.refund",
            "Refund Rent",
            "Process rent refunds.",
            "Property Management",
            "refund",
            "Property Management",
        ),

        (
            "property.maintenance.view",
            "View Maintenance",
            "View property maintenance requests and activities.",
            "Property Management",
            "view",
            "Property Management",
        ),

        (
            "property.maintenance.create",
            "Create Maintenance Requests",
            "Create property maintenance requests.",
            "Property Management",
            "create",
            "Property Management",
        ),

        (
            "property.maintenance.assign",
            "Assign Maintenance",
            "Assign maintenance tasks to personnel.",
            "Property Management",
            "assign",
            "Property Management",
        ),

        (
            "property.maintenance.close",
            "Close Maintenance",
            "Close completed maintenance tasks.",
            "Property Management",
            "close",
            "Property Management",
        ),

        # =========================================================
        # RETAIL & COMMERCE
        # module_name = "Retail & Commerce"
        # =========================================================

        (
            "retail.view",
            "View Retail & Commerce",
            "Access the Retail & Commerce module.",
            "Retail & Commerce",
            "view",
            "Retail & Commerce",
        ),

        (
            "retail.units.create",
            "Create Retail Units",
            "Add retail branches or units to the organization.",
            "Retail & Commerce",
            "create",
            "Retail & Commerce",
        ),

        (
            "retail.units.archive",
            "Archive and Restore Retail Units",
            "Archive retail units and restore archived units.",
            "Retail & Commerce",
            "edit",
            "Retail & Commerce",
        ),

        (
            "retail.units.delete",
            "Permanently Delete Retail Units",
            "Permanently delete archived retail units without retained operational records.",
            "Retail & Commerce",
            "delete",
            "Retail & Commerce",
        ),

        (
            "retail.products.view",
            "View Products",
            "View products and merchandise.",
            "Retail & Commerce",
            "view",
            "Retail & Commerce",
        ),

        (
            "retail.products.create",
            "Create Products",
            "Add products to the catalog.",
            "Retail & Commerce",
            "create",
            "Retail & Commerce",
        ),

        (
            "retail.products.edit",
            "Edit Products",
            "Modify product information.",
            "Retail & Commerce",
            "edit",
            "Retail & Commerce",
        ),

        (
            "retail.products.delete",
            "Delete Products",
            "Remove products from the catalog.",
            "Retail & Commerce",
            "delete",
            "Retail & Commerce",
        ),

        (
            "retail.inventory.view",
            "View Inventory",
            "View stock and inventory levels.",
            "Retail & Commerce",
            "view",
            "Retail & Commerce",
        ),

        (
            "retail.inventory.receive",
            "Receive Stock",
            "Receive goods into inventory.",
            "Retail & Commerce",
            "receive",
            "Retail & Commerce",
        ),

        (
            "retail.inventory.adjust",
            "Adjust Inventory",
            "Make authorized inventory adjustments.",
            "Retail & Commerce",
            "adjust",
            "Retail & Commerce",
        ),

        (
            "retail.inventory.transfer",
            "Transfer Inventory",
            "Transfer stock between locations.",
            "Retail & Commerce",
            "transfer",
            "Retail & Commerce",
        ),

        (
            "retail.sales.view",
            "View Sales",
            "View sales transactions.",
            "Retail & Commerce",
            "view",
            "Retail & Commerce",
        ),

        (
            "retail.sales.create",
            "Create Sales",
            "Create sales transactions.",
            "Retail & Commerce",
            "create",
            "Retail & Commerce",
        ),

        (
            "retail.sales.cancel",
            "Cancel Sales",
            "Cancel authorized sales transactions.",
            "Retail & Commerce",
            "cancel",
            "Retail & Commerce",
        ),

        (
            "retail.sales.refund",
            "Refund Sales",
            "Process authorized sales refunds.",
            "Retail & Commerce",
            "refund",
            "Retail & Commerce",
        ),

        (
            "retail.pos.open",
            "Open POS",
            "Open point-of-sale sessions.",
            "Retail & Commerce",
            "open",
            "Retail & Commerce",
        ),

        (
            "retail.pos.close",
            "Close POS",
            "Close point-of-sale sessions.",
            "Retail & Commerce",
            "close",
            "Retail & Commerce",
        ),

        (
            "retail.suppliers.view",
            "View Suppliers",
            "View retail suppliers.",
            "Retail & Commerce",
            "view",
            "Retail & Commerce",
        ),

        (
            "retail.suppliers.manage",
            "Manage Suppliers",
            "Create, edit, and manage retail suppliers.",
            "Retail & Commerce",
            "manage",
            "Retail & Commerce",
        ),

        (
            "retail.customers.view",
            "View Retail Customers",
            "View retail customer information.",
            "Retail & Commerce",
            "view",
            "Retail & Commerce",
        ),

        (
            "retail.customers.manage",
            "Manage Retail Customers",
            "Create, edit, and manage retail customers.",
            "Retail & Commerce",
            "manage",
            "Retail & Commerce",
        ),

        # =========================================================
        # CONSTRUCTION
        # module_name = "Construction"
        # =========================================================

        (
            "construction.view",
            "View Construction",
            "Access the Construction module.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.projects.view",
            "View Construction Projects",
            "View construction projects.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.projects.create",
            "Create Construction Projects",
            "Create construction projects.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.projects.edit",
            "Edit Construction Projects",
            "Modify construction project information.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.projects.close",
            "Close Construction Projects",
            "Close completed construction projects.",
            "Construction",
            "close",
            "Construction",
        ),

        (
            "construction.sites.view",
            "View Construction Sites",
            "View construction site information.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.sites.manage",
            "Manage Construction Sites",
            "Create, edit, and manage construction sites.",
            "Construction",
            "manage",
            "Construction",
        ),

        (
            "construction.tasks.view",
            "View Construction Tasks",
            "View construction tasks.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.tasks.create",
            "Create Construction Tasks",
            "Create construction tasks.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.tasks.assign",
            "Assign Construction Tasks",
            "Assign construction tasks to workers.",
            "Construction",
            "assign",
            "Construction",
        ),

        (
            "construction.tasks.complete",
            "Complete Construction Tasks",
            "Mark construction tasks as complete.",
            "Construction",
            "complete",
            "Construction",
        ),

        (
            "construction.materials.view",
            "View Construction Materials",
            "View materials used in construction projects.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.materials.receive",
            "Receive Construction Materials",
            "Receive materials for construction projects.",
            "Construction",
            "receive",
            "Construction",
        ),

        (
            "construction.materials.issue",
            "Issue Construction Materials",
            "Issue materials for construction activities.",
            "Construction",
            "issue",
            "Construction",
        ),

        ("construction.resources.request", "Request Construction Resources", "Request materials or equipment for a site activity.", "Construction", "request", "Construction"),
        ("construction.resources.report_usage", "Report Resource Usage", "Report consumed, returned or wasted construction materials.", "Construction", "report", "Construction"),
        ("construction.equipment.view", "View Construction Equipment", "View equipment assigned to construction sites.", "Construction", "view", "Construction"),
        ("construction.equipment.manage", "Manage Construction Equipment", "Register, assign and return construction equipment.", "Construction", "manage", "Construction"),

        (
            "construction.budgets.view",
            "View Construction Budgets",
            "View construction project budgets.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.budgets.edit",
            "Edit Construction Budgets",
            "Modify construction project budgets.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.budgets.approve",
            "Approve Construction Budgets",
            "Approve construction budgets.",
            "Construction",
            "approve",
            "Construction",
        ),

        (
            "construction.contracts.view",
            "View Construction Contracts",
            "View construction contracts.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.contracts.create",
            "Create Construction Contracts",
            "Create construction contracts.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.contracts.edit",
            "Edit Construction Contracts",
            "Modify construction contracts.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.contracts.approve",
            "Approve Construction Contracts",
            "Approve construction contracts.",
            "Construction",
            "approve",
            "Construction",
        ),

        (
            "construction.suppliers.view",
            "View Construction Suppliers",
            "View construction suppliers.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.suppliers.manage",
            "Manage Construction Suppliers",
            "Create, edit, and manage construction suppliers.",
            "Construction",
            "manage",
            "Construction",
        ),

        # =========================================================
        # HOSPITALITY
        # module_name = "Hospitality"
        # =========================================================

        (
            "hospitality.view",
            "View Hospitality",
            "Access the Hospitality module.",
            "Hospitality",
            "view",
            "Hospitality",
        ),

        (
            "hospitality.rooms.view",
            "View Rooms",
            "View rooms and room availability.",
            "Hospitality",
            "view",
            "Hospitality",
        ),

        (
            "hospitality.rooms.manage",
            "Manage Rooms",
            "Create, edit, and manage rooms.",
            "Hospitality",
            "manage",
            "Hospitality",
        ),

        (
            "hospitality.reservations.view",
            "View Reservations",
            "View guest reservations.",
            "Hospitality",
            "view",
            "Hospitality",
        ),

        (
            "hospitality.reservations.create",
            "Create Reservations",
            "Create guest reservations.",
            "Hospitality",
            "create",
            "Hospitality",
        ),

        (
            "hospitality.reservations.edit",
            "Edit Reservations",
            "Modify guest reservations.",
            "Hospitality",
            "edit",
            "Hospitality",
        ),

        (
            "hospitality.reservations.cancel",
            "Cancel Reservations",
            "Cancel guest reservations.",
            "Hospitality",
            "cancel",
            "Hospitality",
        ),

        (
            "hospitality.guests.view",
            "View Guests",
            "View guest information.",
            "Hospitality",
            "view",
            "Hospitality",
        ),

        (
            "hospitality.guests.create",
            "Register Guests",
            "Register hospitality guests.",
            "Hospitality",
            "create",
            "Hospitality",
        ),

        (
            "hospitality.guests.edit",
            "Edit Guests",
            "Edit guest information.",
            "Hospitality",
            "edit",
            "Hospitality",
        ),

        (
            "hospitality.housekeeping.view",
            "View Housekeeping",
            "View housekeeping activities.",
            "Hospitality",
            "view",
            "Hospitality",
        ),

        (
            "hospitality.housekeeping.assign",
            "Assign Housekeeping",
            "Assign housekeeping tasks.",
            "Hospitality",
            "assign",
            "Hospitality",
        ),

        (
            "hospitality.housekeeping.complete",
            "Complete Housekeeping",
            "Mark housekeeping tasks as complete.",
            "Hospitality",
            "complete",
            "Hospitality",
        ),

        (
            "hospitality.services.view",
            "View Hospitality Services",
            "View hospitality services.",
            "Hospitality",
            "view",
            "Hospitality",
        ),

        (
            "hospitality.services.manage",
            "Manage Hospitality Services",
            "Create, edit, and manage hospitality services.",
            "Hospitality",
            "manage",
            "Hospitality",
        ),

        (
            "hospitality.billing.view",
            "View Hospitality Billing",
            "View guest billing information.",
            "Hospitality",
            "view",
            "Hospitality",
        ),

        (
            "hospitality.billing.create",
            "Create Hospitality Charges",
            "Create guest charges and billing records.",
            "Hospitality",
            "create",
            "Hospitality",
        ),

        (
            "hospitality.billing.refund",
            "Refund Hospitality Charges",
            "Process authorized hospitality refunds.",
            "Hospitality",
            "refund",
            "Hospitality",
        ),

                # =========================================================
        # CONSTRUCTION
        # module_name = "Construction"
        # =========================================================

        (
            "construction.view",
            "View Construction",
            "Access the Construction module.",
            "Construction",
            "view",
            "Construction",
        ),

        # -------------------------
        # Projects
        # -------------------------

        (
            "construction.projects.view",
            "View Construction Projects",
            "View construction projects.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.projects.create",
            "Create Construction Projects",
            "Create construction projects.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.projects.edit",
            "Edit Construction Projects",
            "Modify construction project information.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.projects.delete",
            "Delete Construction Projects",
            "Delete construction projects.",
            "Construction",
            "delete",
            "Construction",
        ),

        (
            "construction.projects.close",
            "Close Construction Projects",
            "Close completed construction projects.",
            "Construction",
            "close",
            "Construction",
        ),

        # -------------------------
        # Sites
        # -------------------------

        (
            "construction.sites.view",
            "View Construction Sites",
            "View construction site information.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.sites.create",
            "Create Construction Sites",
            "Create construction sites.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.sites.edit",
            "Edit Construction Sites",
            "Modify construction site information.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.sites.manage",
            "Manage Construction Sites",
            "Manage construction sites and their operational settings.",
            "Construction",
            "manage",
            "Construction",
        ),

        # -------------------------
        # Tasks
        # -------------------------

        (
            "construction.tasks.view",
            "View Construction Tasks",
            "View construction tasks.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.tasks.create",
            "Create Construction Tasks",
            "Create construction tasks.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.tasks.edit",
            "Edit Construction Tasks",
            "Modify construction tasks.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.tasks.delete",
            "Delete Construction Tasks",
            "Delete construction tasks.",
            "Construction",
            "delete",
            "Construction",
        ),

        (
            "construction.tasks.assign",
            "Assign Construction Tasks",
            "Assign construction tasks to workers or contractors.",
            "Construction",
            "assign",
            "Construction",
        ),

        (
            "construction.tasks.complete",
            "Complete Construction Tasks",
            "Mark construction tasks as completed.",
            "Construction",
            "complete",
            "Construction",
        ),

        # -------------------------
        # Milestones
        # -------------------------

        (
            "construction.milestones.view",
            "View Construction Milestones",
            "View project milestones.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.milestones.create",
            "Create Construction Milestones",
            "Create project milestones.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.milestones.edit",
            "Edit Construction Milestones",
            "Modify project milestones.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.milestones.complete",
            "Complete Construction Milestones",
            "Mark project milestones as completed.",
            "Construction",
            "complete",
            "Construction",
        ),

        # -------------------------
        # Contractors
        # -------------------------

        (
            "construction.contractors.view",
            "View Contractors",
            "View construction contractors.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.contractors.create",
            "Add Contractors",
            "Register construction contractors.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.contractors.edit",
            "Edit Contractors",
            "Modify contractor information.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.contractors.delete",
            "Delete Contractors",
            "Delete contractor records.",
            "Construction",
            "delete",
            "Construction",
        ),

        (
            "construction.contractors.assign",
            "Assign Contractors",
            "Assign contractors to construction projects or sites.",
            "Construction",
            "assign",
            "Construction",
        ),

        # -------------------------
        # Materials
        # -------------------------

        (
            "construction.materials.view",
            "View Construction Materials",
            "View construction materials and stock.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.materials.create",
            "Create Construction Materials",
            "Add materials to the construction inventory.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.materials.edit",
            "Edit Construction Materials",
            "Modify construction material information.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.materials.delete",
            "Delete Construction Materials",
            "Delete construction material records.",
            "Construction",
            "delete",
            "Construction",
        ),

        (
            "construction.materials.receive",
            "Receive Construction Materials",
            "Record materials received at a site or storage location.",
            "Construction",
            "receive",
            "Construction",
        ),

        (
            "construction.materials.issue",
            "Issue Construction Materials",
            "Issue materials for construction activities.",
            "Construction",
            "issue",
            "Construction",
        ),

        ("construction.resources.request", "Request Construction Resources", "Request materials or equipment for a site activity.", "Construction", "request", "Construction"),
        ("construction.resources.report_usage", "Report Resource Usage", "Report consumed, returned or wasted construction materials.", "Construction", "report", "Construction"),
        ("construction.equipment.view", "View Construction Equipment", "View equipment assigned to construction sites.", "Construction", "view", "Construction"),
        ("construction.equipment.manage", "Manage Construction Equipment", "Register, assign and return construction equipment.", "Construction", "manage", "Construction"),

        (
            "construction.materials.transfer",
            "Transfer Construction Materials",
            "Transfer materials between construction locations.",
            "Construction",
            "transfer",
            "Construction",
        ),

        (
            "construction.materials.adjust",
            "Adjust Construction Materials",
            "Make authorized inventory adjustments to construction materials.",
            "Construction",
            "adjust",
            "Construction",
        ),

        # -------------------------
        # Budgets
        # -------------------------

        (
            "construction.budgets.view",
            "View Construction Budgets",
            "View construction project budgets.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.budgets.create",
            "Create Construction Budgets",
            "Create construction project budgets.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.budgets.edit",
            "Edit Construction Budgets",
            "Modify construction project budgets.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.budgets.delete",
            "Delete Construction Budgets",
            "Delete construction project budgets.",
            "Construction",
            "delete",
            "Construction",
        ),

        (
            "construction.budgets.approve",
            "Approve Construction Budgets",
            "Approve construction project budgets.",
            "Construction",
            "approve",
            "Construction",
        ),

        (
            "construction.budgets.export",
            "Export Construction Budgets",
            "Export construction budget information.",
            "Construction",
            "export",
            "Construction",
        ),

        # -------------------------
        # Contracts
        # -------------------------

        (
            "construction.contracts.view",
            "View Construction Contracts",
            "View construction contracts.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.contracts.create",
            "Create Construction Contracts",
            "Create construction contracts.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.contracts.edit",
            "Edit Construction Contracts",
            "Modify construction contracts.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.contracts.delete",
            "Delete Construction Contracts",
            "Delete construction contracts.",
            "Construction",
            "delete",
            "Construction",
        ),

        (
            "construction.contracts.approve",
            "Approve Construction Contracts",
            "Approve construction contracts.",
            "Construction",
            "approve",
            "Construction",
        ),

        (
            "construction.contracts.terminate",
            "Terminate Construction Contracts",
            "Terminate active construction contracts.",
            "Construction",
            "terminate",
            "Construction",
        ),

        # -------------------------
        # Site Activities
        # -------------------------

        (
            "construction.activities.view",
            "View Site Activities",
            "View activities recorded at construction sites.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.activities.create",
            "Record Site Activities",
            "Record construction site activities.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.activities.edit",
            "Edit Site Activities",
            "Modify recorded site activities.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.activities.approve",
            "Approve Site Activities",
            "Approve recorded construction site activities.",
            "Construction",
            "approve",
            "Construction",
        ),

        # -------------------------
        # Progress / Monitoring
        # -------------------------

        (
            "construction.progress.view",
            "View Construction Progress",
            "View project and site progress.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.progress.update",
            "Update Construction Progress",
            "Record project and site progress.",
            "Construction",
            "update",
            "Construction",
        ),

        (
            "construction.progress.approve",
            "Approve Construction Progress",
            "Approve reported construction progress.",
            "Construction",
            "approve",
            "Construction",
        ),

        # -------------------------
        # Safety
        # -------------------------

        (
            "construction.safety.view",
            "View Safety Records",
            "View construction safety records and incidents.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.safety.create",
            "Record Safety Information",
            "Record safety inspections, incidents, and observations.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.safety.edit",
            "Edit Safety Records",
            "Modify construction safety records.",
            "Construction",
            "edit",
            "Construction",
        ),

        (
            "construction.safety.approve",
            "Approve Safety Records",
            "Approve construction safety records.",
            "Construction",
            "approve",
            "Construction",
        ),

        # -------------------------
        # Reports
        # -------------------------

        (
            "construction.reports.view",
            "View Construction Reports",
            "View construction-specific reports.",
            "Construction",
            "view",
            "Construction",
        ),

        (
            "construction.reports.create",
            "Create Construction Reports",
            "Generate construction reports.",
            "Construction",
            "create",
            "Construction",
        ),

        (
            "construction.reports.export",
            "Export Construction Reports",
            "Export construction reports.",
            "Construction",
            "export",
            "Construction",
        ),
    ]


    # =============================================================
    # POPULATE PERMISSIONS
    # =============================================================

    with app.app_context():

        for (
            code,
            name,
            description,
            category,
            action,
            module_name,
        ) in permissions:

            module_id = None

            # Resolve module-specific permission to its actual Module ID.
            if module_name is not None:

                module = Module.query.filter_by(
                    name=module_name
                ).first()

                if module is None:
                    print(
                        f"Warning: module '{module_name}' was not found. "
                        f"Skipping permission '{code}'."
                    )
                    continue

                module_id = module.id

            existing = Permission.query.filter_by(
                code=code
            ).first()

            if existing is None:

                db.session.add(
                    Permission(
                        code=code,
                        name=name,
                        description=description,
                        category=category,
                        action=action,
                        module_id=module_id,
                    )
                )

        # Commit once after all permissions have been processed.
        db.session.commit()
        sync_builtin_role_permissions()


    print("Permissions populated successfully.")
    #####################################################################################


def create_app():
    app = Flask(__name__)
    base_dir = os.path.abspath(os.path.dirname(__file__))

    db_dir = os.path.join(base_dir, "models")
    os.makedirs(db_dir, exist_ok=True)

    final = os.path.join(db_dir, "database.sqlite")
    database_url = os.environ.get("DATABASE_URL", "").strip()
    environment = os.environ.get("UOMS_ENV", "development").strip().casefold()
    if database_url:
        selected_database_uri = database_url
    elif environment == "production":
        raise RuntimeError(
            "DATABASE_URL must be configured in production; refusing to fall back to SQLite."
        )
    else:
        selected_database_uri = f"sqlite:///{final}"

    # The factory selects the database. The config loader normalizes and
    # validates that URI without replacing it from another environment value.
    app.config.update(load_app_config(selected_database_uri))

    secret_key = app.config.get("UOMS_SECRET_KEY")
    if not secret_key and app.config.get("UOMS_ENV") == "production":
        raise RuntimeError("UOMS_SECRET_KEY must be configured in production.")
    app.config["SECRET_KEY"] = secret_key or os.urandom(32)
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=app.config.get("UOMS_ENV") == "production",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )

    # initialize database
    db.init_app(app)
    Migrate(app, db, compare_type=True, include_object=_include_migration_object)
    _prepare_upload_storage(app)

    app.before_request(enforce_browser_request_origin)

    @app.get("/healthz")
    def healthz():
        db.session.execute(text("SELECT 1"))
        return {"status": "ok"}, 200

    @app.cli.command("uoms-init-db")
    def initialize_database_command():
        """Legacy bootstrap for a database not yet using versioned migrations."""
        if app.config.get("UOMS_ENV") == "production":
            raise click.ClickException(
                "Do not use this legacy command in production. Baseline an existing "
                "database once, then use `flask db upgrade`."
            )
        initialize_database(app)
        print("UOMS database initialization completed.")

    @app.cli.command("uoms-seed-reference-data")
    def seed_reference_data_command():
        """Seed lookup and permission data after `flask db upgrade`."""
        seed_reference_data(app)
        print("UOMS reference data seeding completed.")

    @app.cli.command("uoms-baseline-existing-db")
    @click.option(
        "--confirm-backup",
        is_flag=True,
        help="Confirm a current, restorable backup exists for the target database.",
    )
    def baseline_existing_database_command(confirm_backup):
        """Upgrade and baseline a pre-Alembic UOMS database once, after backup."""
        from sqlalchemy import inspect

        if not confirm_backup:
            raise click.ClickException(
                "Take and verify a restorable database backup, then rerun with --confirm-backup."
            )

        with app.app_context():
            tables = set(inspect(db.engine).get_table_names())
            if "alembic_version" in tables:
                raise click.ClickException(
                    "This database already has Alembic tracking; use `flask db upgrade`."
                )
            if not tables or not {"users", "organizations"}.issubset(tables):
                raise click.ClickException(
                    "This does not look like an existing UOMS database. "
                    "For a fresh database, run `flask db upgrade`."
                )

        # Apply the existing idempotent add-only upgrades before recording the
        # current schema as the initial versioned migration baseline.
        # Keep the one-time schema baseline data-neutral. In particular, do not
        # reseed global modules or synchronize role permissions on an existing
        # workspace database while establishing its migration version.
        upgrade_legacy_schema(app)
        from alembic.autogenerate import compare_metadata
        from alembic.migration import MigrationContext

        with app.app_context(), db.engine.connect() as connection:
            migration_context = MigrationContext.configure(
                connection,
                opts={
                    "compare_type": True,
                    "include_object": _include_migration_object,
                },
            )
            differences = compare_metadata(migration_context, db.metadata)
        if differences:
            raise click.ClickException(
                "The existing schema differs from the migration baseline. "
                "Nothing was stamped; inspect `flask db check` and reconcile the schema first."
            )
        migrate_stamp(revision="head")
        print(
            "Database validated and stamped at the initial migration baseline."
        )

    @app.before_request
    def validate_login_session_version():
        email = session.get("email")
        if not email:
            return None
        user = User.query.filter_by(email=email).first()
        if user is None or user.account_status != AccountStatus.ACTIVE:
            session.clear()
            return None
        preference = UserPreference.query.filter_by(user_id=user.id).first()
        current_version = preference.auth_version if preference else 0
        if session.get("auth_version", 0) != current_version:
            session.clear()
        return None

    @app.context_processor
    def inject_workspace_permissions():
        user = current_workspace_user()
        permissions = set(workspace_permission_codes(user))
        return {
            "workspace_user": user,
            "workspace_owner": is_initial_workspace_owner(user),
            "workspace_permissions": permissions,
            "can_workspace_permission": lambda code: code in permissions,
        }

    app.register_blueprint(real_estate_bp)
    app.register_blueprint(home_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(analytics_bp)
    app.register_blueprint(billing_bp)
    app.register_blueprint(workspace_modules_bp)
    app.register_blueprint(setup_bp)
    app.register_blueprint(finance_bp)
    app.register_blueprint(calendar_bp, url_prefix="/dashboard")
    app.register_blueprint(reports_bp)
    app.register_blueprint(employees_bp)
    app.register_blueprint(construction_bp)
    app.register_blueprint(retail_bp)
    app.register_blueprint(people_bp, url_prefix="/dashboard")
    app.register_blueprint(users_bp)
    #app.register_blueprint(tenants_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(mobile_api_bp)
    app.register_blueprint(suppliers_bp)
    init_integrations(app)
    return app

app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=app.config.get("UOMS_ENV") != "production")

"""if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=5000,
        debug=app.config.get("UOMS_ENV") != "production",
        ssl_context=("certs/cert.pem", "certs/key.pem")
    )"""
