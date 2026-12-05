"""Internal-only sitewide blockchain settlement, never an HTTP view.

A trusted RPC/indexer verifier is REQUIRED; callers cannot mark an order paid
using a browser-supplied tx hash or a settings flag. Database writes (receipt,
ledger, paid order, fulfillment outbox) commit atomically. Merchant does not
approve individual purchases. All public integrations remain disabled.
"""
from datetime import timedelta
from decimal import Decimal
import hashlib
import json
import re

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import LedgerEntry
from .invoicing import RECEIVERS
from .models import CommerceInvoice, CommerceReceipt, CommerceFulfillment
from .policy import CommercePolicyError, order_snapshot


class SettlementRejected(ValueError):
    pass


def _normalized_transaction(invoice,tx_hash):
    if type(tx_hash) is not str:
        raise SettlementRejected("Invalid transaction identifier")
    normalized=tx_hash.lower()
    pattern=(r"0x[0-9a-f]{64}" if invoice.asset=="ETH"
             else r"[0-9a-f]{64}")
    if re.fullmatch(pattern,normalized) is None:
        raise SettlementRejected("Invalid mainnet transaction identifier")
    return normalized


def _verify_evidence(invoice,normalized,proof):
    """Recheck independent evidence against every immutable invoice field."""
    if not isinstance(proof,dict):
        raise SettlementRejected("No independent final-chain evidence")
    expected=RECEIVERS.get(invoice.asset)
    if not expected:
        raise SettlementRejected("Unsupported asset")
    network,recipient,_=expected
    mode=invoice.payer_binding_mode
    if mode == CommerceInvoice.PayerBinding.SIGNED_WALLET:
        if (not invoice.expected_sender
            or not invoice.sender_challenge_id
            or invoice.sender_signature_verified_at is None):
            raise SettlementRejected("Unsupported or altered signed-wallet invoice")
        expected_sender=invoice.expected_sender
    elif mode == CommerceInvoice.PayerBinding.GUEST_CHAIN_SENDER:
        if invoice.site_key != "mojprop" or invoice.asset != "TRX":
            raise SettlementRejected("Guest-chain settlement is MojProp TRX only")
        if (invoice.expected_sender is not None
            or invoice.sender_challenge_id is not None
            or invoice.sender_signature_verified_at is not None):
            raise SettlementRejected("Guest invoice contains signed-wallet fields")
        expected_sender=None
    else:
        raise SettlementRejected("Unsupported payer binding mode")
    if (invoice.network!=network or invoice.recipient.lower()!=recipient.lower()
        or invoice.total_usd<=0):
        raise SettlementRejected("Unsupported or altered payment invoice")
    if not (invoice.issued_at<invoice.expires_at
            <=invoice.issued_at+timedelta(minutes=10)):
        raise SettlementRejected("Invalid locked payment window")
    block_time=proof.get("block_timestamp")
    if (block_time is None or timezone.is_naive(block_time)
        or not invoice.issued_at<=block_time<=invoice.expires_at):
        raise SettlementRejected("Transfer was not mined within the quote window")
    sender=proof.get("sender")
    if type(sender) is not str or not sender.strip():
        raise SettlementRejected("Finalized transfer sender is missing")
    if mode == CommerceInvoice.PayerBinding.SIGNED_WALLET:
        sender_matches=sender.lower()==expected_sender.lower()
    else:
        # TRON Base58Check addresses are case-sensitive; never lowercase them.
        sender_matches=(sender==sender.strip() and len(sender) in (34,35))
    recipient_matches=(proof.get("recipient")==recipient if mode == CommerceInvoice.PayerBinding.GUEST_CHAIN_SENDER
                       else proof.get("recipient","").lower()==recipient.lower())
    if (
        proof.get("finalized") is not True
        or proof.get("order_id")!=invoice.order_id
        or proof.get("network")!=invoice.network
        or proof.get("tx_hash")!=normalized
        or not sender_matches
        or not recipient_matches
        or type(proof.get("amount_atomic")) is not int
        or proof.get("amount_atomic")!=int(invoice.amount_atomic)
        or proof.get("backend")!=network+"-verified"
    ):
        raise SettlementRejected("Unverified, wrong-chain, or mismatched transfer")
    verified_sender=(expected_sender if mode == CommerceInvoice.PayerBinding.SIGNED_WALLET else sender)
    normalized_proof={
        "network":invoice.network, "tx_hash":normalized,
        "order_id":invoice.order_id, "sender":verified_sender,
        "recipient":recipient, "amount_atomic":invoice.amount_atomic,
        "block_timestamp":block_time.isoformat(),
        "finalized":True,"backend":proof["backend"],
        "payer_binding_mode":mode,
    }
    digest=hashlib.sha256(
        json.dumps(normalized_proof,sort_keys=True,separators=(",",":"))
        .encode("utf-8")
    ).hexdigest()
    return digest,block_time,verified_sender


def settle_order_invoice(invoice_id,tx_hash,*,trusted_chain_verifier):
    """Atomic settlement for any configured USD multi-item order.

    trusted_chain_verifier is installed server-side and MUST fetch verified
    finalized receipts. The function has no public URL, and production flags
    default to False; no caller-provided evidence dictionary is accepted.
    """
    if getattr(settings,"MPW_COMMERCE_SETTLEMENT_ENABLED",False) is not True:
        raise SettlementRejected("Sitewide settlement is not released")
    if type(invoice_id) is not int or invoice_id<=0 or not callable(trusted_chain_verifier):
        raise SettlementRejected("Missing trusted settlement parameters")
    invoice=(CommerceInvoice.objects.select_related("order")
             .filter(pk=invoice_id).first())
    if invoice is None:
        raise SettlementRejected("Invoice missing")
    tx=_normalized_transaction(invoice,tx_hash)
    ref="mpw-commerce:"+invoice.network+":"+tx
    if invoice.status==CommerceInvoice.Status.PAID:
        if (invoice.order.status=="paid"
            and CommerceReceipt.objects.filter(invoice=invoice,network=invoice.network,tx_hash=tx).exists()
            and LedgerEntry.objects.filter(order=invoice.order,reference=ref).exists()):
            return "already_paid"
        raise SettlementRejected("Invoice already paid with another transaction")
    if invoice.status!=CommerceInvoice.Status.AWAITING:
        raise SettlementRejected("Invoice not payable")
    proof=trusted_chain_verifier(invoice,tx)
    digest,finalized_at,verified_sender=_verify_evidence(invoice,tx,proof)

    with transaction.atomic():
        current=(CommerceInvoice.objects.select_for_update()
                 .select_related("order","order__customer").get(pk=invoice_id))
        order=(current.order.__class__.objects.select_for_update()
               .get(pk=current.order_id))
        if current.status!=CommerceInvoice.Status.AWAITING or order.status!="pending":
            raise SettlementRejected("Order payment changed during verification")
        fixed=("asset","network","recipient","payer_binding_mode","expected_sender","amount_atomic",
               "total_usd","quote_usd_per_asset","quote_observed_at",
               "issued_at","expires_at","sender_challenge_id",
               "sender_signature_verified_at","site_key")
        if any(getattr(current,f)!=getattr(invoice,f) for f in fixed):
            raise SettlementRejected("Payment invoice changed during verification")
        from .models import CommerceOrderRequest
        cart=CommerceOrderRequest.objects.filter(order_id=order.pk).first()
        if cart is None or cart.site_key != current.site_key:
            raise SettlementRejected("Order and invoice site identity mismatch")
        try:
            total,items=order_snapshot(order,site_key=current.site_key)
        except CommercePolicyError as exc:
            raise SettlementRejected(str(exc)) from exc
        if total!=current.total_usd or order.currency!="USD":
            raise SettlementRejected("Order total or currency mismatch")
        CommerceReceipt.objects.create(
            invoice=current,network=current.network,tx_hash=tx,
            sender=verified_sender,recipient=current.recipient,
            amount_atomic=current.amount_atomic,evidence_digest=digest,
            backend=proof["backend"],finalized_at=finalized_at,
        )
        LedgerEntry.objects.create(
            order=order,payment_intent=None,entry_type="payment",amount=total,
            currency="USD",reference=ref,
            metadata={"commerce_invoice_id":current.pk,
                      "network":current.network,"tx_hash":tx,
                      "evidence_digest":digest,"payer_binding_mode":current.payer_binding_mode,
                      "verified_sender":verified_sender},
        )
        for item,kind in items:
            status={
                "digital":CommerceFulfillment.Status.READY,
                "subscription":CommerceFulfillment.Status.QUEUED,
                "service":CommerceFulfillment.Status.QUEUED,
                "physical":CommerceFulfillment.Status.DISPATCH,
            }[kind]
            CommerceFulfillment.objects.create(item=item,kind=kind,status=status)
        current.status=CommerceInvoice.Status.PAID
        current.save(update_fields=["status"])
        order.status="paid"
        order.save(update_fields=["status","updated_at"])
    return "paid"
