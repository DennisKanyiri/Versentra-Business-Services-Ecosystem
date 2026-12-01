"""Property business connections are available only for current tenancies."""

from datetime import date, datetime

from sqlalchemy import or_

from ..models import db
from ..models.core.business_connections import ConnectionStatus
from ..models.modules.property.leases import PropertyLease
from ..models.modules.property.properties import Property
from ..models.modules.property.tenants import Tenant
from ..models.modules.property.units import PropertyUnit


ACTIVE_LEASE_STATUSES = ("active", "expiring_soon")


def active_lease_for_tenant(tenant, *, today=None):
    """Return the tenant's current lease, scoped to its own organization."""
    if tenant is None or tenant.archived_at is not None:
        return None
    today = today or date.today()
    return (
        PropertyLease.query
        .join(Property, PropertyLease.property_id == Property.id)
        .join(PropertyUnit, PropertyLease.unit_id == PropertyUnit.id)
        .filter(
            PropertyLease.tenant_id == tenant.id,
            PropertyLease.property_id == PropertyUnit.property_id,
            Property.organization_id == tenant.organization_id,
            PropertyLease.start_date <= today,
            or_(PropertyLease.end_date.is_(None), PropertyLease.end_date >= today),
            # Comparing lowercased values accepts older rows that stored a
            # different case while keeping the server's lease status decisive.
            db.func.lower(PropertyLease.status).in_(ACTIVE_LEASE_STATUSES),
        )
        .order_by(PropertyLease.start_date.desc(), PropertyLease.id.desc())
        .first()
    )


def is_property_connection(connection):
    return bool(
        connection
        and connection.module
        and (connection.module.name or "").strip().casefold() == "property management"
    )


def property_connection_has_active_tenancy(connection):
    """Check both sides of the connection and its active, current property lease."""
    if (
        not is_property_connection(connection)
        or (connection.relationship_type or "").strip().casefold() != "tenant"
    ):
        return False
    tenant = Tenant.query.filter_by(
        connection_id=connection.id,
        organization_id=connection.organization_id,
        user_id=connection.user_id,
        mobile_user_id=connection.mobile_user_id,
    ).first()
    return active_lease_for_tenant(tenant) is not None


def active_tenant_for_identity(organization_id, *, user_id=None, mobile_user_id=None):
    """Find an account-linked tenant with a current lease for the business."""
    if user_id is None and mobile_user_id is None:
        return None
    tenants = Tenant.query.filter_by(
        organization_id=organization_id,
        user_id=user_id,
        mobile_user_id=mobile_user_id,
        archived_at=None,
    ).order_by(Tenant.id.desc()).all()
    return next(
        (tenant for tenant in tenants if active_lease_for_tenant(tenant) is not None),
        None,
    )


def reconcile_property_connection(connection):
    """Revoke stale links, restoring revoked links only when a current lease exists."""
    if not is_property_connection(connection):
        return True, False

    has_active_tenancy = property_connection_has_active_tenancy(connection)
    changed = False
    if not has_active_tenancy and connection.status != ConnectionStatus.REVOKED:
        connection.status = ConnectionStatus.REVOKED
        connection.updated_at = datetime.utcnow()
        changed = True
    elif has_active_tenancy and connection.status == ConnectionStatus.REVOKED:
        # A later valid lease re-establishes the property relationship.
        connection.status = ConnectionStatus.ACTIVE
        connection.updated_at = datetime.utcnow()
        changed = True

    return connection.status == ConnectionStatus.ACTIVE and has_active_tenancy, changed
