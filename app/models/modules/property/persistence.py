from copy import deepcopy
from datetime import date, datetime

from flask import g
from sqlalchemy.orm import selectinload
from ... import db
from ...core.branches import Branch
from ...core.business_connections import BusinessConnection
from ...core.employees import Employee
from ...core.modules import Module
from ...core.organizations import Organization
from ...core.users import User
from .buildings import PropertyBuilding
from .leases import PropertyLease
from .maintenance import PropertyMaintenance
from .properties import Property
from .property_expenses import PropertyExpense
from .rent_payments import PropertyRentPayment
from .tenants import Tenant
from .units import PropertyUnit
from .utilities import PropertyUtility


def _public_id(row, prefix):
    return row.public_id or f"{prefix}-{row.id}"


def _date_value(value):
    return value.isoformat() if value else None


def _datetime_value(value):
    return value.isoformat() if value else None


def _parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10]) if value else None


def _parse_datetime(value):
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value) if value else None


def current_property_store():
    return g.property_management_store


def organization_view():
    return g.property_management_organization_view


def load_property_store(user):
    organization = db.session.get(Organization, user.organization_id)
    if organization is None:
        return False

    properties = Property.query.filter_by(organization_id=organization.id).all()
    property_ids = [row.id for row in properties]
    buildings = PropertyBuilding.query.options(
        selectinload(PropertyBuilding.property)
    ).filter(
        PropertyBuilding.property_id.in_(property_ids)
    ).all() if property_ids else []
    units = PropertyUnit.query.options(
        selectinload(PropertyUnit.property),
        selectinload(PropertyUnit.building),
    ).filter(
        PropertyUnit.property_id.in_(property_ids)
    ).all() if property_ids else []
    leases = PropertyLease.query.options(
        selectinload(PropertyLease.property),
        selectinload(PropertyLease.unit),
        selectinload(PropertyLease.tenant),
        selectinload(PropertyLease.renewed_from),
    ).filter(
        PropertyLease.property_id.in_(property_ids)
    ).all() if property_ids else []
    lease_ids = [row.id for row in leases]
    tenants = Tenant.query.filter_by(organization_id=organization.id).all()
    payments = PropertyRentPayment.query.options(
        selectinload(PropertyRentPayment.lease).selectinload(PropertyLease.unit),
        selectinload(PropertyRentPayment.lease).selectinload(PropertyLease.property),
        selectinload(PropertyRentPayment.lease).selectinload(PropertyLease.tenant),
    ).filter(
        PropertyRentPayment.lease_id.in_(lease_ids)
    ).all() if lease_ids else []
    expenses = PropertyExpense.query.options(
        selectinload(PropertyExpense.property),
        selectinload(PropertyExpense.building),
        selectinload(PropertyExpense.unit),
    ).filter(
        PropertyExpense.property_id.in_(property_ids)
    ).all() if property_ids else []
    maintenance = PropertyMaintenance.query.options(
        selectinload(PropertyMaintenance.property),
        selectinload(PropertyMaintenance.building),
        selectinload(PropertyMaintenance.unit),
        selectinload(PropertyMaintenance.tenant),
    ).filter(
        PropertyMaintenance.property_id.in_(property_ids)
    ).all() if property_ids else []
    utilities = PropertyUtility.query.options(
        selectinload(PropertyUtility.property),
        selectinload(PropertyUtility.unit),
    ).filter(
        PropertyUtility.property_id.in_(property_ids)
    ).all() if property_ids else []

    rows = {
        # Legacy and mobile-created records may not have a public_id yet. The
        # in-memory store already exposes a stable fallback ID for those rows;
        # key the ORM lookup with the same ID so updates reuse the existing row
        # instead of attempting to insert a duplicate record.
        "properties": {_public_id(row, "prop"): row for row in properties},
        "buildings": {_public_id(row, "bld"): row for row in buildings},
        "units": {_public_id(row, "unit"): row for row in units},
        "tenants": {_public_id(row, "tenant"): row for row in tenants},
        "leases": {_public_id(row, "lease"): row for row in leases},
        "payments": {_public_id(row, "pay"): row for row in payments},
        "expenses": {_public_id(row, "exp"): row for row in expenses},
        "maintenance": {_public_id(row, "maint"): row for row in maintenance},
        "utilities": {_public_id(row, "util"): row for row in utilities},
    }

    store = {
        "properties": [
            {
                "id": _public_id(row, "prop"), "name": row.name,
                "type": row.property_type, "address": row.address,
                "latitude": row.latitude, "longitude": row.longitude,
                "description": row.description, "image": row.image,
                "viewing_image": row.viewing_image, "images": row.images or [],
                "status": row.status, "manager_id": str(row.manager_employee_id) if row.manager_employee_id else None,
                "archived_at": _datetime_value(row.archived_at),
            }
            for row in properties
        ],
        "buildings": [
            {
                "id": _public_id(row, "bld"), "property_id": _public_id(row.property, "prop"),
                "name": row.name, "floors": row.floors, "status": row.status,
            }
            for row in buildings
        ],
        "units": [
            {
                "id": _public_id(row, "unit"), "building_id": _public_id(row.building, "bld") if row.building else None,
                "property_id": _public_id(row.property, "prop"), "unit_number": row.unit_number,
                "floor": row.floor, "unit_type": row.unit_type, "bedrooms": row.bedrooms,
                "bathrooms": row.bathrooms, "size_sqm": row.size_sqm, "rent": row.rent,
                "deposit": row.deposit, "service_charge": row.service_charge,
                "payment_frequency": row.payment_frequency, "payment_due_day": row.payment_due_day,
                "status": row.status, "parking_spaces": row.parking_spaces,
                "meter_electricity": row.meter_electricity, "meter_water": row.meter_water,
                "images": row.images or [], "notes": row.notes,
            }
            for row in units
        ],
        "tenants": [
            {
                "id": _public_id(row, "tenant"), "tenant_number": row.tenant_number,
                "name": row.legal_name, "phone": row.phone, "email": row.email,
                "id_number": row.id_number, "emergency_contact": row.emergency_contact,
                "employer": row.employer, "status": (row.status or "Active").lower(),
                "user_id": row.user_id, "system_tenant_id": row.id,
                "mobile_user_id": row.mobile_user_id,
                "connection_id": row.connection_id,
                "unit_reference": row.unit_reference, "invitation_code": row.invitation_code,
                "archived_at": _datetime_value(row.archived_at),
            }
            for row in tenants
        ],
        "leases": [
            {
                "id": _public_id(row, "lease"), "tenant_id": _public_id(row.tenant, "tenant"),
                "unit_id": _public_id(row.unit, "unit"), "property_id": _public_id(row.property, "prop"),
                "start_date": _date_value(row.start_date), "end_date": _date_value(row.end_date),
                "rent": row.rent, "deposit": row.deposit, "service_charge": row.service_charge,
                "payment_frequency": row.payment_frequency, "payment_due_day": row.payment_due_day,
                "grace_period_days": row.grace_period_days, "notice_period_days": row.notice_period_days,
                "occupant_count": row.occupant_count,
                "status": row.status, "terminated_at": _datetime_value(row.terminated_at),
                "renewed_from_id": _public_id(row.renewed_from, "lease") if row.renewed_from else None,
            }
            for row in leases
        ],
        "payments": [
            {
                "id": _public_id(row, "pay"), "lease_id": _public_id(row.lease, "lease"),
                "unit_id": _public_id(row.lease.unit, "unit"),
                "property_id": _public_id(row.lease.property, "prop"),
                "tenant_id": _public_id(row.lease.tenant, "tenant"),
                "date": _date_value(row.payment_date), "amount": row.amount,
                "applied_amount": row.applied_amount, "type": row.payment_type,
                "period": row.period, "method": row.method, "reference": row.reference,
                "credit_issued": row.credit_issued, "credit_used": row.credit_used,
                "credit_refunded": row.credit_refunded, "surplus_action": row.surplus_action,
                "late_fee_amount": row.late_fee_amount, "late_fee_waived": row.late_fee_waived,
            }
            for row in payments
        ],
        "expenses": [
            {
                "id": _public_id(row, "exp"), "property_id": _public_id(row.property, "prop"),
                "building_id": _public_id(row.building, "bld") if row.building else None,
                "unit_id": _public_id(row.unit, "unit") if row.unit else None,
                "category": row.category, "amount": row.amount, "date": _date_value(row.expense_date),
                "supplier": row.supplier, "payment_method": row.payment_method,
                "recurring": row.recurring, "frequency": row.frequency, "notes": row.notes,
                "allocation_mode": row.allocation_mode, "unit_ids": row.unit_ids or [],
                "allocation_basis": row.allocation_basis or "per_lease",
                "lease_charge_amount": row.lease_charge_amount,
            }
            for row in expenses
        ],
        "maintenance": [
            {
                "id": _public_id(row, "maint"), "property_id": _public_id(row.property, "prop"),
                "building_id": _public_id(row.building, "bld") if row.building else None,
                "unit_id": _public_id(row.unit, "unit") if row.unit else None,
                "tenant_id": _public_id(row.tenant, "tenant") if row.tenant else None,
                "issue": row.issue, "priority": row.priority, "status": row.status,
                "assigned_to": row.assigned_to, "cost": row.cost,
                "reported_date": _date_value(row.reported_date), "notes": row.notes,
            }
            for row in maintenance
        ],
        "utilities": [
            {
                "id": _public_id(row, "util"), "property_id": _public_id(row.property, "prop"),
                "unit_id": _public_id(row.unit, "unit") if row.unit else None,
                "utility_type": row.utility_type, "meter_number": row.meter_number,
                "previous_reading": row.previous_reading, "current_reading": row.current_reading,
                "reading_date": _date_value(row.reading_date), "rate": row.rate,
            }
            for row in utilities
        ],
    }

    g.property_management_user = user
    g.property_management_organization = organization
    g.property_management_organization_view = {"id": organization.id, "name": organization.name}
    g.property_management_module = Module.query.filter_by(name="Property Management").first()
    g.property_management_rows = rows
    g.property_management_store = store
    g.property_management_baseline = deepcopy(store)
    return True


def _row_id(collection, public_id):
    row = g.property_management_rows[collection].get(public_id)
    if row is None:
        raise ValueError(f"Missing {collection} record for reference {public_id}.")
    return row.id


def _ensure_row(collection, model, public_id):
    row = g.property_management_rows[collection].get(public_id)
    if row is None:
        row = model(public_id=public_id)
        g.property_management_rows[collection][public_id] = row
    return row


def _changed_items(collection):
    original = {item["id"]: item for item in g.property_management_baseline[collection]}
    return [
        item for item in g.property_management_store[collection]
        if original.get(item["id"]) != item
    ]


def _remove_deleted(collection, model, removed_ids):
    rows = g.property_management_rows[collection]
    for public_id in removed_ids:
        row = rows.pop(public_id, None)
        if row is None:
            continue
        if collection == "properties":
            branch = db.session.get(Branch, row.branch_id)
            db.session.delete(row)
            db.session.flush()
            if branch:
                Employee.query.filter_by(branch_id=branch.id).update(
                    {"branch_id": None}, synchronize_session=False
                )
                db.session.delete(branch)
        elif collection == "tenants" and row.connection_id:
            connection = db.session.get(BusinessConnection, row.connection_id)
            db.session.delete(row)
            db.session.flush()
            if connection:
                db.session.delete(connection)
        else:
            db.session.delete(row)


def persist_property_store():
    store = g.property_management_store
    baseline = g.property_management_baseline
    if store == baseline:
        return False

    removals = (
        ("payments", PropertyRentPayment),
        ("maintenance", PropertyMaintenance),
        ("utilities", PropertyUtility),
        ("expenses", PropertyExpense),
        ("leases", PropertyLease),
        ("units", PropertyUnit),
        ("buildings", PropertyBuilding),
        ("tenants", Tenant),
        ("properties", Property),
    )
    for collection, model in removals:
        before = {row["id"] for row in baseline[collection]}
        after = {row["id"] for row in store[collection]}
        _remove_deleted(collection, model, before - after)

    for item in _changed_items("properties"):
        row = g.property_management_rows["properties"].get(item["id"])
        if row is None:
            module = g.property_management_module
            if module is None:
                raise ValueError("Property Management module is not configured.")
            branch = Branch(
                organization_id=g.property_management_organization.id,
                module_id=module.id,
                name=item["name"],
                code=item["id"],
                description=item.get("description"),
            )
            db.session.add(branch)
            db.session.flush()
            row = Property(
                public_id=item["id"],
                organization_id=g.property_management_organization.id,
                branch_id=branch.id,
                property_number=f"PM-{uuid4_hex()}",
                name=item["name"],
            )
            db.session.add(row)
            db.session.flush()
            g.property_management_rows["properties"][item["id"]] = row
        row.name = item["name"]
        row.property_type = item.get("type")
        row.address = item.get("address")
        row.latitude = item.get("latitude")
        row.longitude = item.get("longitude")
        row.description = item.get("description")
        row.image = item.get("image")
        row.viewing_image = item.get("viewing_image")
        row.images = item.get("images") or []
        row.status = item.get("status", "active")
        row.is_active = row.status != "archived"
        row.archived_at = _parse_datetime(item.get("archived_at"))
        row.manager_employee_id = _employee_id(item.get("manager_id"))
        branch = row.branch
        branch.name = row.name
        branch.is_active = row.is_active

    for item in _changed_items("buildings"):
        property_id = _row_id("properties", item["property_id"])
        row = _ensure_row("buildings", PropertyBuilding, item["id"])
        row.property_id = property_id
        row.name = item["name"]
        row.floors = int(item.get("floors") or 1)
        row.status = item.get("status", "active")
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    for item in _changed_items("units"):
        property_id = _row_id("properties", item["property_id"])
        building_id = _row_id("buildings", item["building_id"]) if item.get("building_id") else None
        row = _ensure_row("units", PropertyUnit, item["id"])
        row.property_id = property_id
        row.building_id = building_id
        for field in (
            "unit_number", "unit_type", "bedrooms", "bathrooms", "size_sqm", "rent",
            "deposit", "service_charge", "payment_frequency", "payment_due_day", "status",
            "parking_spaces", "meter_electricity", "meter_water", "notes",
        ):
            if field in item:
                setattr(row, field, item[field])
        row.floor = int(item.get("floor") or 1)
        row.images = item.get("images") or []
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    for item in _changed_items("tenants"):
        row = _ensure_row("tenants", Tenant, item["id"])
        if not row.public_id:
            row.public_id = item["id"]
        row.organization_id = g.property_management_organization.id
        row.tenant_number = item["tenant_number"]
        row.legal_name = item["name"]
        row.phone = item.get("phone")
        row.email = item.get("email")
        row.id_number = item.get("id_number")
        row.emergency_contact = item.get("emergency_contact")
        row.employer = item.get("employer")
        row.status = (item.get("status") or "active").capitalize()
        row.archived_at = _parse_datetime(item.get("archived_at"))
        row.unit_reference = item.get("unit_reference")
        row.invitation_code = item.get("invitation_code")
        account_id = _tenant_user_id(item)
        row.user_id = account_id
        row.mobile_user_id = _tenant_mobile_user_id(item)
        connection = db.session.get(BusinessConnection, item["connection_id"]) if item.get("connection_id") else None
        if connection and (
            connection.organization_id != g.property_management_organization.id
            or connection.module_id != g.property_management_module.id
            or connection.relationship_type != "tenant"
        ):
            raise ValueError("Tenant connection must belong to this organization.")
        row.connection_id = connection.id if connection else None
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    for item in _changed_items("leases"):
        property_id = _row_id("properties", item["property_id"])
        unit_id = _row_id("units", item["unit_id"])
        tenant_id = _row_id("tenants", item["tenant_id"])
        row = _ensure_row("leases", PropertyLease, item["id"])
        row.property_id = property_id
        row.unit_id = unit_id
        row.tenant_id = tenant_id
        row.start_date = _parse_date(item.get("start_date"))
        row.end_date = _parse_date(item.get("end_date"))
        for field in (
            "rent", "deposit", "service_charge", "payment_frequency", "payment_due_day",
            "grace_period_days", "notice_period_days", "status",
            "occupant_count",
        ):
            if field in item:
                setattr(row, field, item[field])
        row.terminated_at = _parse_datetime(item.get("terminated_at"))
        row.renewed_from_id = _row_id("leases", item["renewed_from_id"]) if item.get("renewed_from_id") else None
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    for item in _changed_items("payments"):
        lease_id = _row_id("leases", item["lease_id"])
        row = _ensure_row("payments", PropertyRentPayment, item["id"])
        row.lease_id = lease_id
        row.amount = item["amount"]
        row.applied_amount = item.get("applied_amount", item["amount"])
        row.credit_issued = item.get("credit_issued", 0)
        row.credit_used = item.get("credit_used", 0)
        row.credit_refunded = item.get("credit_refunded", 0)
        row.payment_type = item.get("type", "rent")
        row.period = item["period"]
        row.payment_date = _parse_date(item.get("date"))
        row.method = item["method"]
        row.reference = item.get("reference")
        row.surplus_action = item.get("surplus_action", "carry")
        row.late_fee_amount = item.get("late_fee_amount", 0)
        row.late_fee_waived = bool(item.get("late_fee_waived", False))
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    for item in _changed_items("expenses"):
        property_id = _row_id("properties", item["property_id"])
        building_id = _row_id("buildings", item["building_id"]) if item.get("building_id") else None
        unit_id = _row_id("units", item["unit_id"]) if item.get("unit_id") else None
        row = _ensure_row("expenses", PropertyExpense, item["id"])
        row.property_id = property_id
        row.building_id = building_id
        row.unit_id = unit_id
        row.category = item["category"]
        row.amount = item["amount"]
        row.expense_date = _parse_date(item.get("date"))
        row.supplier = item.get("supplier")
        row.payment_method = item.get("payment_method")
        row.recurring = bool(item.get("recurring"))
        row.frequency = item.get("frequency", "One-time")
        row.notes = item.get("notes")
        row.allocation_mode = item.get("allocation_mode", "none")
        row.unit_ids = item.get("unit_ids") or []
        row.allocation_basis = item.get("allocation_basis", "per_lease")
        row.lease_charge_amount = item.get("lease_charge_amount")
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    for item in _changed_items("maintenance"):
        property_id = _row_id("properties", item["property_id"])
        building_id = _row_id("buildings", item["building_id"]) if item.get("building_id") else None
        unit_id = _row_id("units", item["unit_id"]) if item.get("unit_id") else None
        tenant_id = _row_id("tenants", item["tenant_id"]) if item.get("tenant_id") else None
        row = _ensure_row("maintenance", PropertyMaintenance, item["id"])
        row.property_id = property_id
        row.building_id = building_id
        row.unit_id = unit_id
        row.tenant_id = tenant_id
        for field in ("issue", "priority", "status", "assigned_to", "cost", "notes"):
            if field in item:
                setattr(row, field, item[field])
        row.reported_date = _parse_date(item.get("reported_date"))
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    for item in _changed_items("utilities"):
        property_id = _row_id("properties", item["property_id"])
        unit_id = _row_id("units", item["unit_id"]) if item.get("unit_id") else None
        row = _ensure_row("utilities", PropertyUtility, item["id"])
        row.property_id = property_id
        row.unit_id = unit_id
        for field in ("utility_type", "meter_number", "previous_reading", "current_reading", "rate"):
            setattr(row, field, item[field])
        row.reading_date = _parse_date(item.get("reading_date"))
        if row.id is None:
            db.session.add(row)
            db.session.flush()

    db.session.flush()
    return True


def _employee_id(value):
    if value in (None, ""):
        return None
    try:
        employee_id = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Property manager must reference an employee in this organization.") from exc
    employee = Employee.query.filter_by(
        id=employee_id,
        organization_id=g.property_management_organization.id,
    ).first()
    if employee is None:
        raise ValueError("Property manager must reference an employee in this organization.")
    return employee.id


def _tenant_user_id(item):
    value = item.get("user_id")
    if value:
        try:
            user = db.session.get(User, int(value))
        except (TypeError, ValueError) as exc:
            raise ValueError("Tenant account reference is invalid.") from exc
        if user is None:
            raise ValueError("Tenant account reference does not exist.")
        return user.id
    return None


def _tenant_mobile_user_id(item):
    value = item.get("mobile_user_id")
    if value:
        try:
            from ...mobile import MobileUser
            mobile_user = db.session.get(MobileUser, int(value))
        except (TypeError, ValueError) as exc:
            raise ValueError("Tenant mobile account reference is invalid.") from exc
        if mobile_user is None:
            raise ValueError("Tenant mobile account reference does not exist.")
        return mobile_user.id
    return None


def uuid4_hex():
    from uuid import uuid4

    return uuid4().hex[:12].upper()


def store_has_database_changes():
    return g.property_management_store != g.property_management_baseline
