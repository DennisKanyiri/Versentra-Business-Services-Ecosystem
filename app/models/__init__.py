from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

# Import all models so SQLAlchemy discovers them
from .core.users import User
from .core.organizations import Organization
from .core.roles import Role
from .core.modules import Module
from .core.organization_modules import OrganizationModule
from .core.workspace_subscription import WorkspaceSubscription
from .core.StkPushAttempt import StkPushAttempt
from .core.stk_push_configuration import StkPushConfiguration
from .core.branches import Branch
from .core.employees import Employee
from .core.employee_profile import EmployeeProfile
from .core.employee_attendance import EmployeeAttendance
from .core.employee_payroll_settings import EmployeePayrollSettings
from .core.employee_payment import EmployeePayment, EmployeePaymentGroup
from .core.workspace_billing_support import WorkspaceBillingSupportRequest
from .core.finance_transaction import FinanceTransaction
from .core.saved_report import SavedReport
from .core.calendar_event import CalendarEvent
from .core.user_preferences import UserPreference, WorkspaceNotification

# Core models
from app.models.core.permissions import Permission
from app.models.core.employee_roles import EmployeeRole
from app.models.core.permission_overrides import PermissionOverride
from app.models.core.role_scopes import RoleScope
from ..models.core.business_connections import BusinessConnection
from .core.suppliers import Supplier

# Module models
from app.models.modules.property.tenants import Tenant
from app.models.modules.property.buildings import PropertyBuilding
from app.models.modules.property.units import PropertyUnit
from app.models.modules.property.leases import PropertyLease
from app.models.modules.property.rent_payments import PropertyRentPayment
from app.models.modules.property.property_expenses import PropertyExpense
from app.models.modules.property.maintenance import PropertyMaintenance
from app.models.modules.property.utilities import PropertyUtility
from app.models.modules.retail.customers import RetailCustomer
from app.models.modules.retail.entities import (
    RetailActivity,
    RetailBranchProfile,
    RetailCustomerBranch,
    RetailProduct,
    RetailSale,
    RetailSaleItem,
    RetailStockMovement,
)
from app.models.modules.construction.projects import ConstructionSite, ConstructionRecord
from app.models.modules.construction.procurement import ConstructionMaterial, ConstructionProcurementRecord
from app.models.modules.construction.material_transactions import ConstructionResourceTransaction
from app.models.modules.property.properties import Property
from app.models.modules.property.availability_requests import PropertyAvailabilityRequest
from app.models.modules.property.policies import PropertyPolicy, PropertyLeasePolicySnapshot
from .mobile import (
    MobileBusinessJoinRequest,
    MobileConversation,
    MobileCustomerNotification,
    MobileMessage,
    MobileOtpChallenge,
    MobilePayment,
    MobileQrNonce,
    MobileUser,
    MobileUserBusinessJoinRequest,
    MobileUserConversation,
    MobileUserDevice,
    MobileUserMessage,
    MobileUserNotification,
    MobileUserPhone,
)

#from .real_estate.estate import Estate
#from .real_estate.tenant import Tenant
