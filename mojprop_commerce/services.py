"""Explicit-alias, fail-closed commerce services for the MojProp tenant."""
from datetime import datetime
from decimal import Decimal
import re
import uuid

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import ChainReceipt, Invoice, LedgerEntry, Order, WalletChallenge, WalletNonceClaim


class PaymentEvidenceRejected(ValidationError):
    pass


def claim_wallet_nonce_once(nonce_digest, invoice_ref, *, using="mojprop"):
    """Atomically claim a verified wallet challenge for exactly one invoice.

    This is called only after server-side signature recovery. The separate
    WalletNonceClaim row makes proof replay prevention independent from
    Invoice/WalletChallenge.consumed_at, which remains reserved for payment
    settlement. All reads and writes stay on the explicit tenant alias.
    """
    if using != "mojprop":
        raise PaymentEvidenceRejected("Wallet nonce claims require the mojprop database alias")
    if not isinstance(nonce_digest, str) or re.fullmatch(r"[a-f0-9]{64}", nonce_digest) is None:
        raise PaymentEvidenceRejected("A lowercase SHA-256 nonce digest is required")
    if not isinstance(invoice_ref, str) or len(invoice_ref) > 64:
        raise PaymentEvidenceRejected("A valid invoice reference is required")
    try:
        invoice_ref = uuid.UUID(invoice_ref)
    except (ValueError, TypeError, AttributeError) as exc:
        raise PaymentEvidenceRejected("A canonical invoice UUID is required") from exc

    now = timezone.now()
    with transaction.atomic(using=using):
        invoice = (
            Invoice.objects.using(using)
            .select_for_update()
            .select_related("order")
            .filter(invoice_ref=invoice_ref)
            .first()
        )
        if (
            invoice is None
            or invoice.status != Invoice.Status.AWAITING
            or invoice.expires_at <= now
        ):
            return False

        challenge = (
            WalletChallenge.objects.using(using)
            .select_for_update()
            .filter(challenge_ref=invoice.wallet_challenge_ref)
            .first()
        )
        if (
            challenge is None
            or challenge.nonce_digest != nonce_digest
            or challenge.buyer_id != invoice.order.buyer_id
            or challenge.network != invoice.network
            or challenge.address != invoice.expected_sender
            or challenge.expires_at <= now
            or challenge.verified_at is not None
            or challenge.consumed_at is not None
        ):
            return False

        try:
            # Nested savepoint lets a duplicate unique claim fail closed without
            # leaving the outer transaction unusable.
            with transaction.atomic(using=using):
                WalletNonceClaim.objects.using(using).create(
                    challenge=challenge,
                    invoice=invoice,
                    buyer_id=invoice.order.buyer_id,
                    nonce_digest=nonce_digest,
                    claimed_at=now,
                )
        except IntegrityError:
            return False

        challenge.verified_at = now
        challenge.save(using=using, update_fields=["verified_at"])
        return True


def validate_invoice_receipt_match(*, invoice, challenge, network, sender, recipient, amount_atomic):
    """Pure invariant check shared by the verifier service and unit tests."""
    now = timezone.now()
    if (
        challenge is None
        or challenge.verified_at is None
        or challenge.consumed_at is not None
        or challenge.expires_at <= now
    ):
        raise PaymentEvidenceRejected("A fresh, unexpired verified wallet-ownership challenge is required")
    if invoice.expires_at <= now or invoice.status != Invoice.Status.AWAITING:
        raise PaymentEvidenceRejected("Invoice is expired or is not awaiting payment")
    if challenge.challenge_ref != invoice.wallet_challenge_ref:
        raise PaymentEvidenceRejected("Wallet challenge is not bound to this invoice")
    if challenge.buyer_id != invoice.order.buyer_id:
        raise PaymentEvidenceRejected("Wallet challenge belongs to a different buyer")
    if challenge.address != sender or challenge.network != network:
        raise PaymentEvidenceRejected("Transaction sender does not match the verified wallet")
    atomic_amount = str(amount_atomic)
    if not atomic_amount.isascii() or not atomic_amount.isdigit() or int(atomic_amount) <= 0:
        raise PaymentEvidenceRejected("Receipt amount must be a positive canonical atomic-unit integer")
    expected = (invoice.network, invoice.recipient, invoice.expected_sender, invoice.amount_atomic)
    observed = (network, recipient, sender, atomic_amount)
    if expected != observed:
        raise PaymentEvidenceRejected("Chain receipt does not match immutable invoice and payer binding")


def record_finalized_native_receipt(*, invoice_ref, network, txid, sender, recipient,
                                    amount_atomic, block_number, evidence_digest,
                                    verifier, finalized_at, using="mojprop"):
    """Fail closed until a trusted TRON verifier can mint verified evidence.

    These keyword arguments are caller-controlled data, not proof of chain
    inclusion or finality. Never persist them as a paid receipt. A future
    adapter must validate canonical mainnet transfer semantics, invoice
    binding, and finality, then pass a typed verifier-issued evidence object.
    """
    raise PaymentEvidenceRejected(
        "No trusted TRON verifier adapter is installed; caller-supplied receipt "
        "fields cannot settle an invoice"
    )


def append_ledger_entry(*, buyer, idempotency_key, entry_type, amount, currency,
                        source_ref, order=None, metadata=None, using="mojprop"):
    """Append an idempotent ledger row; corrections must use compensating rows."""
    if using != "mojprop":
        raise ValidationError("MojProp ledger writes require the mojprop database alias")
    row = LedgerEntry(
        buyer=buyer, order=order, idempotency_key=idempotency_key,
        entry_type=entry_type, amount=amount, currency=currency,
        source_ref=source_ref, metadata=metadata or {},
    )
    # The unique key is the concurrency arbiter. Use an inner savepoint so a
    # duplicate insert can be recovered without poisoning the outer transaction.
    with transaction.atomic(using=using):
        try:
            with transaction.atomic(using=using):
                row.save(using=using, force_insert=True)
            return row, True
        except IntegrityError:
            existing = LedgerEntry.objects.using(using).filter(
                idempotency_key=idempotency_key
            ).first()
            if existing is None:
                raise
            same_payload = (
                existing.buyer_id == buyer.pk
                and existing.order_id == (order.pk if order else None)
                and existing.entry_type == entry_type
                and existing.amount == amount
                and existing.currency == currency
                and existing.source_ref == source_ref
                and existing.metadata == (metadata or {})
            )
            if not same_payload:
                raise ValidationError(
                    "Ledger idempotency key was reused with different accounting data."
                )
            return existing, False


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


def _delivery_receipt_payload_matches(existing, *, subscription_id, issue_id,
                                        recipient_subject, channel, delivered_at,
                                        evidence_digest):
    """Compare every immutable delivery field before treating a retry as idempotent."""
    return (
        existing.subscription_id == subscription_id
        and existing.issue_id == issue_id
        and existing.recipient_subject == recipient_subject
        and existing.channel == channel
        and existing.delivered_at == delivered_at
        and existing.evidence_digest == evidence_digest
    )


def record_signal_delivery(*, subscription_id, issue_id, channel, evidence_digest,
                           idempotency_key, delivered_at, using="mojprop"):
    """Record a delivery receipt only for an active paid subscription and published issue."""
    if using != "mojprop":
        raise ValidationError("MojProp signal delivery requires the mojprop database alias")
    from .models import ResearchIssue, SignalDeliveryReceipt, SignalSubscription
    if (not isinstance(evidence_digest, str) or len(evidence_digest) != 64
            or any(c not in "0123456789abcdef" for c in evidence_digest)):
        raise ValidationError("Delivery evidence must be lowercase SHA-256")
    if (not isinstance(idempotency_key, str) or not idempotency_key
            or len(idempotency_key) > 128):
        raise ValidationError("A bounded delivery idempotency key is required")
    if (not isinstance(channel, str) or not channel.strip() or len(channel) > 32):
        raise ValidationError("A bounded delivery channel is required")
    if (not isinstance(delivered_at, datetime)
            or timezone.is_naive(delivered_at)):
        raise ValidationError("Delivery timestamp must be timezone-aware")
    with transaction.atomic(using=using):
        subscription = SignalSubscription.objects.using(using).select_for_update().select_related("buyer").get(pk=subscription_id)
        issue = ResearchIssue.objects.using(using).get(pk=issue_id, status=ResearchIssue.Status.PUBLISHED)
        if subscription.status != "active" or not subscription.starts_at or not subscription.ends_at:
            raise ValidationError("An active bounded subscription is required")
        if not (subscription.starts_at <= delivered_at <= subscription.ends_at):
            raise ValidationError("Delivery timestamp is outside the paid subscription term")
        if subscription.plan_id != issue.plan_id:
            raise ValidationError("Research issue is outside the subscribed plan")
        recipient_subject = subscription.buyer.subject_id
        existing = SignalDeliveryReceipt.objects.using(using).filter(
            idempotency_key=idempotency_key
        ).first()
        if existing is None:
            # A subscription/issue pair is also unique. Treat a repeated delivery
            # as idempotent only when the complete original payload is identical.
            existing = SignalDeliveryReceipt.objects.using(using).filter(
                subscription=subscription, issue=issue
            ).first()
        if existing:
            if _delivery_receipt_payload_matches(
                existing, subscription_id=subscription.pk, issue_id=issue.pk,
                recipient_subject=recipient_subject, channel=channel,
                delivered_at=delivered_at, evidence_digest=evidence_digest,
            ):
                return existing, False
            raise ValidationError("Delivery retry conflicts with the original immutable receipt")
        return SignalDeliveryReceipt.objects.using(using).create(
            subscription=subscription, issue=issue, channel=channel,
            recipient_subject=recipient_subject,
            delivered_at=delivered_at, evidence_digest=evidence_digest,
            idempotency_key=idempotency_key,
        ), True



def create_starter30_simulation_link(*, invoice_ref, legacy_invoice_owner_id, legacy_payment_id, using="mojprop"):
    """Create the explicit commerce-to-simulation identity bridge after legacy issuance.

    This records identity only. It does not verify a wallet, settle a payment, or
    activate an entitlement/account. Both records must already exist on the tenant DB.
    """
    from django.db import transaction
    from .models import Invoice, OrderLine, Starter30SimulationLink
    from prop_firm.models import PropSimulationInvoiceOwner, PropSimulationPayment

    if using != "mojprop":
        raise PaymentEvidenceRejected("Starter30 identity mapping requires the MojProp tenant database.")
    if not isinstance(invoice_ref, uuid.UUID):
        try:
            invoice_ref = uuid.UUID(str(invoice_ref))
        except (TypeError, ValueError, AttributeError) as exc:
            raise PaymentEvidenceRejected("Canonical commerce invoice UUID is required.") from exc
    if not isinstance(legacy_invoice_owner_id, int) or legacy_invoice_owner_id <= 0:
        raise PaymentEvidenceRejected("A persisted legacy invoice-owner ID is required.")
    if not isinstance(legacy_payment_id, int) or legacy_payment_id <= 0:
        raise PaymentEvidenceRejected("A persisted legacy payment ID is required.")

    with transaction.atomic(using=using):
        invoice = Invoice.objects.using(using).select_for_update().select_related("order__buyer").get(invoice_ref=invoice_ref)
        if invoice.status != Invoice.Status.AWAITING or invoice.order.status != Order.Status.AWAITING:
            raise PaymentEvidenceRejected("Only an awaiting canonical invoice/order can be linked.")
        lines = list(OrderLine.objects.using(using).filter(order_id=invoice.order_id).select_related("product"))
        if len(lines) != 1 or lines[0].product.sku != "mojprop-starter30":
            raise PaymentEvidenceRejected("Canonical order must contain exactly one Starter30 line.")
        try:
            owner = PropSimulationInvoiceOwner.objects.using(using).select_for_update().get(pk=legacy_invoice_owner_id)
            payment = PropSimulationPayment.objects.using(using).select_for_update().get(pk=legacy_payment_id)
        except (PropSimulationInvoiceOwner.DoesNotExist, PropSimulationPayment.DoesNotExist) as exc:
            raise PaymentEvidenceRejected("Persisted legacy Starter30 owner/payment pair was not found.") from exc
        if payment.invoice_owner_id != owner.pk or not owner.invoice_ref.startswith("MOJPROP30-"):
            raise PaymentEvidenceRejected("Legacy payment is not bound to the supplied invoice owner.")
        if payment.status != PropSimulationPayment.Status.AWAITING or payment.amount_sun != 30_000_000:
            raise PaymentEvidenceRejected("Legacy payment must be awaiting the exact Starter30 amount.")
        if payment.product != "MOJPROP-STARTER30" or payment.network != "tron-mainnet":
            raise PaymentEvidenceRejected("Legacy payment product/network does not match Starter30.")
        if payment.recipient != invoice.recipient or invoice.network != "tron-mainnet" or invoice.asset != "TRX":
            raise PaymentEvidenceRejected("Legacy and canonical invoice network/asset/recipient do not match.")
        if invoice.amount_atomic != "30000000" or invoice.order.total != Decimal("30") or invoice.order.currency != "TRX":
            raise PaymentEvidenceRejected("Canonical Starter30 order must be exactly 30 TRX.")
        if owner.buyer_email_digest != invoice.order.buyer.email_digest or owner.identity.email_digest != invoice.order.buyer.email_digest:
            raise PaymentEvidenceRejected("Legacy and canonical buyer identity digests do not match.")
        if payment.terms_acceptance_ref != owner.contract_version:
            raise PaymentEvidenceRejected("Legacy payment terms do not match the invoice owner contract.")
        if payment.expires_at <= timezone.now() or invoice.expires_at <= timezone.now():
            raise PaymentEvidenceRejected("Expired legacy or canonical invoice cannot be linked.")
        if owner.settlement_verified:
            raise PaymentEvidenceRejected("Settled legacy invoice owners cannot be newly linked.")
        existing = Starter30SimulationLink.objects.using(using).filter(invoice=invoice).first()
        if existing:
            if (existing.legacy_invoice_owner_id, existing.legacy_payment_id) == (owner.pk, payment.pk):
                return existing
            raise PaymentEvidenceRejected("Canonical invoice is already linked to a different legacy record.")
        return Starter30SimulationLink.objects.using(using).create(
            invoice=invoice, order_line=lines[0], legacy_invoice_ref=owner.invoice_ref,
            legacy_invoice_owner_id=owner.pk, legacy_payment_id=payment.pk, adapter_version=1,
        )