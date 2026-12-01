"""Adapter from confirmed M-PESA results to the existing property rent ledger."""

from datetime import date
from decimal import Decimal

from .. import db
from ..models.core.StkPushAttempt import StkPushAttempt
from ..models.core.business_connections import BusinessConnection
from ..models.modules.property.policies import PropertyLeasePolicySnapshot
from ..models.modules.property.rent_payments import PropertyRentPayment


class LedgerRejected(ValueError):
    """A confirmed provider payment cannot be safely applied automatically."""


def post_confirmed_rent_payment(attempt, *, receipt, amount, paid_at):
    """Post a confirmed amount to PropertyRentPayment exactly once.

    The STK attempt is bound to the mobile user's property connection and lease.
    A receipt is never posted to another lease, and overpayment-refund policies
    are left for reconciliation because UOMS has no automated refund provider.
    """
    from ..models.modules.property.leases import PropertyLease
    from ..models.modules.property.tenants import Tenant
    from ..routes.mobile_api import _tenant_payment_summary

    lease = db.session.get(PropertyLease, attempt.lease_id)
    if lease is None or lease.unit is None or lease.property is None or lease.tenant is None:
        raise LedgerRejected("The original tenancy could not be resolved.")
    tenant = lease.tenant
    connection = db.session.get(BusinessConnection, attempt.relationship_id)
    if (
        connection is None
        or connection.id != tenant.connection_id
        or connection.organization_id != lease.property.organization_id
        or tenant.organization_id != lease.property.organization_id
        or connection.relationship_type != "tenant"
    ):
        raise LedgerRejected("The payment attempt no longer matches its original tenant connection.")
    if attempt.customer_type == "mobile_customer":
        if tenant.mobile_user_id != attempt.customer_id or connection.mobile_user_id != attempt.customer_id:
            raise LedgerRejected("The payment attempt no longer matches its original mobile customer.")
    elif attempt.customer_type == "workspace_user":
        if tenant.user_id != attempt.customer_id or connection.user_id != attempt.customer_id:
            raise LedgerRejected("The payment attempt no longer matches its original customer account.")
    else:
        raise LedgerRejected("The payment attempt has an invalid customer identity type.")
    existing = PropertyRentPayment.query.filter_by(reference=receipt).first()
    if existing is not None:
        if existing.lease_id == lease.id:
            return existing.public_id
        raise LedgerRejected("This M-PESA receipt is already recorded against another lease.")

    try:
        payment_amount = Decimal(str(amount)).quantize(Decimal("0.01"))
    except Exception:
        raise LedgerRejected("The confirmed amount is invalid.") from None
    if payment_amount <= 0 or payment_amount != Decimal(str(attempt.amount)).quantize(Decimal("0.01")):
        raise LedgerRejected("The confirmed amount does not match the requested amount.")
    payment_date = paid_at.date() if hasattr(paid_at, "date") else date.today()
    summary = _tenant_payment_summary(lease, lease.unit, lease.property, as_of=attempt.created_at.date())
    if summary["period"] != attempt.period:
        raise LedgerRejected("The rent period changed before the payment could be posted.")

    snapshot = PropertyLeasePolicySnapshot.query.filter_by(lease_id=lease.id).first()
    policy = snapshot.configuration_snapshot if snapshot and isinstance(snapshot.configuration_snapshot, dict) else {}
    rules = policy.get("payment_rules", {}) if isinstance(policy, dict) else {}
    if not isinstance(rules, dict):
        rules = {}
    due_remaining = max(Decimal(str(summary["amount_due"])) - Decimal(str(summary["paid_for_period"])), Decimal("0"))
    credit_balance = max(Decimal(str(summary["credit_balance"])), Decimal("0"))
    credit_used = min(credit_balance, due_remaining)
    cash_applied = min(payment_amount, max(due_remaining - credit_used, Decimal("0")))
    surplus = max(payment_amount - cash_applied, Decimal("0"))
    if rules.get("partial_payments") is False and cash_applied + credit_used < due_remaining:
        raise LedgerRejected("The saved lease policy does not allow partial payments.")
    if surplus and rules.get("allow_overpayments") is False:
        raise LedgerRejected("The saved lease policy does not allow overpayments.")
    surplus_action = rules.get("overpayment_action", "carry")
    if surplus and surplus_action == "refund":
        raise LedgerRejected("An overpayment refund must be reconciled manually; no refund integration is configured.")

    public_id = f"pay-stk-{attempt.id}"
    payment = PropertyRentPayment(
        public_id=public_id,
        lease_id=lease.id,
        amount=float(payment_amount),
        applied_amount=float(cash_applied + credit_used),
        credit_issued=float(surplus if surplus_action == "carry" else 0),
        credit_used=float(credit_used),
        credit_refunded=0,
        payment_type="rent",
        period=attempt.period,
        payment_date=payment_date,
        method="M-PESA STK Push",
        reference=receipt,
        surplus_action=surplus_action,
        late_fee_amount=float(summary.get("late_fee_due") or 0),
        late_fee_waived=False,
    )
    db.session.add(payment)
    db.session.flush()
    return payment.public_id
