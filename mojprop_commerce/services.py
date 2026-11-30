"""Explicit-alias, fail-closed commerce services for the MojProp tenant."""
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import ChainReceipt, Invoice, LedgerEntry, Order


class PaymentEvidenceRejected(ValidationError):
    pass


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
        expected = (invoice.network, invoice.recipient, invoice.amount_atomic)
        observed = (network, recipient, str(amount_atomic))
        if expected != observed:
            raise PaymentEvidenceRejected("Chain receipt does not match immutable invoice")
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
