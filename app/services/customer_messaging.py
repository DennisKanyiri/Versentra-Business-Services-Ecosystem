"""RBAC-aware access checks for mobile-customer business conversations."""

from ..models.core.business_connections import BusinessConnection, ConnectionStatus
from ..models.modules.property.tenants import Tenant
from ..security.workspace_permissions import has_workspace_permission
from .property_connections import active_lease_for_tenant


def staff_can_access_customer_conversation(user, conversation, permission):
    """Return permission and tenancy context for a staff member's conversation."""
    connection = BusinessConnection.query.filter_by(
        id=conversation.business_connection_id,
        organization_id=user.organization_id,
        status=ConnectionStatus.ACTIVE,
    ).first()
    if (
        connection is None
        or connection.module is None
        or connection.mobile_user_id != conversation.mobile_user_id
    ):
        return False, None
    tenant = Tenant.query.filter_by(
        connection_id=connection.id,
        organization_id=user.organization_id,
    ).first()
    if tenant is None or tenant.mobile_user_id != conversation.mobile_user_id:
        return False, None
    lease = active_lease_for_tenant(tenant)
    if lease is None or lease.property is None or lease.unit is None:
        return False, None
    allowed = (
        has_workspace_permission(user, permission)
        or has_workspace_permission(user, permission, module_id=connection.module_id)
        or has_workspace_permission(
            user,
            permission,
            module_id=connection.module_id,
            resource_type="property",
            resource_id=lease.property_id,
        )
    )
    if not allowed:
        return False, None
    return True, {
        "connection": connection,
        "tenant": tenant,
        "lease": lease,
        "property": lease.property,
    }
