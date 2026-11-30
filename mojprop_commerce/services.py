"""Explicit-alias, fail-closed commerce services for the MojProp tenant."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import ChainReceipt, Invoice, LedgerEntry, Order, WalletChallenge


class PaymentEvidenceRejected(ValidationError):
    pass


def validate_invoice_receipt_match(*, invoice, challenge, network, sender, recipient, amount_atomic):
    """Pure invariant check shared by the verifier service and unit tests."""
    if challenge is None or challenge.verified_at is None or challenge.consumed_at is not None:
        raise PaymentEvidenceRejected("A fresh verified wallet-ownership challenge is required")
    if challenge.address != sender or challenge.network != network:
        raise PaymentEvidenceRejected("Transaction sender does not match the verified wallet")
    expected = (invoice.network, invoice.recipient, invoice.expected_sender, invoice.amount_atomic)
    observed = (network, recipient, sender, str(amount_atomic))
    if expected != observed:
        raise PaymentEvidenceRejected("Chain receipt does not match immutable invoice and payer binding")


def record_finalized_native_receipt(*, invoice_ref, network, txid, sender, recipient,
                                    amount_atomic, block_number, evidence_digest,
                                    verifier, finalized_at, using="mojprop"):
    """Record only independently verified finality; never trusts a client paid flag.

    The caller must obtain and validate evidence from its chain-verifier adapter.
    This function performs immutable invoice matching and atomic idempotent state
    transition on one explicitly selected database alias.
    """
    if using != "mojprop":
        raise PaymentEvidenceRejected("MojProp payment writes require the mojprop database alias")
    if len(evidence_digest) != 64 or any(c not in "0123456789abcdef" for c in evidence_digest):
        raise PaymentEvidenceRejected("Evidence digest must be lowercase SHA-256")
    if not txid or not sender or not verifier or int(block_number) <= 0:
        raise PaymentEvidenceRejected("Incomplete finalized-chain evidence")
    with transaction.atomic(using=using):
        try:
            invoice = Invoice.objects.using(using).select_for_update().select_related("order").get(invoice_ref=invoice_ref)
        except Invoice.DoesNotExist as exc:
            raise PaymentEvidenceRejected("Unknown MojProp invoice") from exc
        if invoice.status == Invoice.Status.PAID:
            existing = ChainReceipt.objects.using(using).filter(invoice=invoice).first()
            if existing and existing.network == network and existing.txid == txid:
                return existing, False
            raise PaymentEvidenceRejected("Invoice already settled with different evidence")
        if invoice.status != Invoice.Status.AWAITING or invoice.expires_at <= timezone.now():
            raise PaymentEvidenceRejected("Invoice is not payable")
        try:
            challenge = WalletChallenge.objects.using(using).select_for_update().get(
                challenge_ref=invoice.wallet_challenge_ref, buyer_id=invoice.order.buyer_id
            )
        except WalletChallenge.DoesNotExist as exc:
            raise PaymentEvidenceRejected("Invoice wallet challenge is missing") from exc
        validate_invoice_receipt_match(
            invoice=invoice, challenge=challenge, network=network, sender=sender,
            recipient=recipient, amount_atomic=amount_atomic,
        )
        try:
            receipt = ChainReceipt.objects.using(using).create(
                invoice=invoice, network=network, txid=txid, sender=sender,
                recipient=recipient, amount_atomic=str(amount_atomic),
                block_number=int(block_number), evidence_digest=evidence_digest,
                verifier=verifier, finalized_at=finalized_at,
            )
        except IntegrityError as exc:
            raise PaymentEvidenceRejected("Transaction already attributed or invoice already receipted") from exc
        invoice.status = Invoice.Status.PAID
        invoice.save(using=using, update_fields=["status", "updated_at"])
        order = Order.objects.using(using).select_for_update().get(pk=invoice.order_id)
        order.status = Order.Status.PAID
        order.save(using=using, update_fields=["status", "updated_at"])
        challenge.consumed_at = timezone.now()
        challenge.save(using=using, update_fields=["consumed_at"])
        return receipt, True


def append_ledger_entry(*, buyer, idempotency_key, entry_type, amount, currency,
                        source_ref, order=None, metadata=None, using="mojprop"):
    """Append an idempotent ledger row; corrections must use compensating rows."""
    if using != "mojprop":
        raise ValidationError("MojProp ledger writes require the mojprop database alias")
    existing = LedgerEntry.objects.using(using).filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing, False
    row = LedgerEntry(
        buyer=buyer, order=order, idempotency_key=idempotency_key,
        entry_type=entry_type, amount=amount, currency=currency,
        source_ref=source_ref, metadata=metadata or {},
    )
    row.save(using=using, force_insert=True)
    return row, True


def activate_signal_subscription(*, order_line_id, plan_code, starts_at, using="mojprop"):
    """Grant a signal term only after the same tenant DB proves finalized payment."""
    if using != "mojprop":
        raise ValidationError("MojProp signal activation requires the mojprop database alias")
    from .models import SignalPlan, SignalSubscription, OrderLine
    with transaction.atomic(using=using):
        line = OrderLine.objects.using(using).select_for_update().select_related("order", "product").get(pk=order_line_id)
        if line.order.status != Order.Status.PAID:
            raise ValidationError("A paid order is required before signal activation")
        invoice = Invoice.objects.using(using).filter(order_id=line.order_id, status=Invoice.Status.PAID).first()
        if not invoice or not ChainReceipt.objects.using(using).filter(invoice=invoice).exists():
            raise ValidationError("Finalized chain receipt is required before signal activation")
        if line.product.product_type != "signal":
            raise ValidationError("Order line is not a signal product")
        plan = SignalPlan.objects.using(using).get(code=plan_code, active=True)
        if line.unit_price != plan.price or line.order.currency != plan.currency:
            raise ValidationError("Paid order line does not match the active signal plan price")
        existing = SignalSubscription.objects.using(using).filter(order_line=line).first()
        if existing:
            return existing, False
        from datetime import timedelta
        return SignalSubscription.objects.using(using).create(
            buyer_id=line.order.buyer_id, order_line=line, plan=plan,
            status="active", starts_at=starts_at,
            ends_at=starts_at + timedelta(days=plan.duration_days),
        ), True


def record_signal_delivery(*, subscription_id, issue_id, channel, evidence_digest,
                           idempotency_key, delivered_at, using="mojprop"):
    """Record a delivery receipt only for an active paid subscription and published issue."""
    if using != "mojprop":
        raise ValidationError("MojProp signal delivery requires the mojprop database alias")
    from .models import ResearchIssue, SignalDeliveryReceipt, SignalSubscription
    if len(evidence_digest) != 64 or any(c not in "0123456789abcdef" for c in evidence_digest):
        raise ValidationError("Delivery evidence must be lowercase SHA-256")
    with transaction.atomic(using=using):
        subscription = SignalSubscription.objects.using(using).select_for_update().get(pk=subscription_id)
        issue = ResearchIssue.objects.using(using).get(pk=issue_id, status=ResearchIssue.Status.PUBLISHED)
        if subscription.status != "active" or not subscription.starts_at or not subscription.ends_at:
            raise ValidationError("An active bounded subscription is required")
        if not (subscription.starts_at <= delivered_at <= subscription.ends_at):
            raise ValidationError("Delivery timestamp is outside the paid subscription term")
        if subscription.plan_id != issue.plan_id:
            raise ValidationError("Research issue is outside the subscribed plan")
        existing = SignalDeliveryReceipt.objects.using(using).filter(idempotency_key=idempotency_key).first()
        if existing:
            if existing.subscription_id == subscription.pk and existing.issue_id == issue.pk:
                return existing, False
            raise ValidationError("Delivery idempotency key was reused for another issue")
        return SignalDeliveryReceipt.objects.using(using).create(
            subscription=subscription, issue=issue, channel=channel,
            recipient_subject=subscription.buyer.subject_id,
            delivered_at=delivered_at, evidence_digest=evidence_digest,
            idempotency_key=idempotency_key,
        ), True
