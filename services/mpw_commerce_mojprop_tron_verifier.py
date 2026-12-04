"""MojProp-only bridge from independently solidified TRON RPC evidence
to the internal CommerceInvoice settlement evidence contract.

This module is server-side only. It accepts an invoice object loaded by the
settlement service and a transaction hash; it never trusts browser-supplied
sender, recipient, amount, block time, confirmation or provider metadata.
It does not expose a URL, enable a release flag, or broadcast transactions.
"""
from decimal import Decimal
import re

from django.utils import timezone

from core.models import LedgerEntry
from mpw_commerce.models import CommerceReceipt
from services.mpw_trx_walletless_core import (
    InvoiceIntent,
    PaymentHold,
    verify_two_source_transfer,
)

_TX = re.compile(r"^[0-9a-f]{64}$")
_BACKEND = "tron-mainnet-verified"


def verify_mojprop_tron_invoice(invoice, tx_hash):
    """Return the exact immutable proof dict required by settle_order_invoice.

    Only MojProp TRX invoices are accepted. Both provider observations are
    fetched independently on the server and must agree on native TRX transfer,
    sender, recipient, exact SUN amount and finalized block timestamp.
    """
    if (
        getattr(invoice, "site_key", None) != "mojprop"
        or getattr(invoice, "asset", None) != "TRX"
        or getattr(invoice, "network", None) != "tron-mainnet"
    ):
        raise PaymentHold("MojProp TRON verifier refuses another tenant or asset")

    if type(tx_hash) is not str:
        raise PaymentHold("Invalid transaction identifier")
    normalized = tx_hash.lower()
    if _TX.fullmatch(normalized) is None:
        raise PaymentHold("Invalid mainnet transaction identifier")

    amount_text = str(invoice.amount_atomic)
    if not amount_text.isdigit() or str(int(amount_text)) != amount_text:
        raise PaymentHold("Non-canonical native SUN amount")
    amount_sun = int(amount_text)
    if amount_sun <= 0:
        raise PaymentHold("Invalid native SUN amount")

    # Import the release-gated provider factory lazily. It checks the owner's
    # provider-independence attestation and fresh finalized heads on each run.
    from services.mpw_trx_commercial_chain import read_only_independent_pair

    pair = read_only_independent_pair()
    if (
        getattr(pair, "audited_as_independent", False) is not True
        or not pair.identifier_a
        or not pair.identifier_b
        or pair.identifier_a == pair.identifier_b
        or not callable(pair.prove_a)
        or not callable(pair.prove_b)
    ):
        raise PaymentHold("Two independently attested TRON providers are required")

    intent = InvoiceIntent(
        order_id=int(invoice.order_id),
        customer_id=int(invoice.order.customer_id),
        network=invoice.network,
        recipient=invoice.recipient,
        amount_sun=amount_sun,
        usd_total=Decimal(invoice.total_usd),
        issued_at=invoice.issued_at,
        expires_at=invoice.expires_at,
        quote_usd_per_trx=Decimal(invoice.quote_usd_per_asset),
    )

    first = pair.prove_a(normalized)
    second = pair.prove_b(normalized)
    if first.source_id != pair.identifier_a or second.source_id != pair.identifier_b:
        raise PaymentHold("TRON provider identity does not match pinned configuration")

    def tx_already_consumed(network, txid):
        if CommerceReceipt.objects.filter(network=network, tx_hash=txid).exists():
            return True
        return LedgerEntry.objects.filter(reference__in=(
            "mpw-commerce:" + network + ":" + txid,
            "walletless:" + network + ":" + txid,
        )).exists()

    verified_tx, verified_sender = verify_two_source_transfer(
        intent, first, second, tx_previously_consumed=tx_already_consumed,
    )
    if verified_tx != normalized or verified_sender.lower() != invoice.expected_sender.lower():
        raise PaymentHold("Finalized transfer sender does not match signed buyer wallet")
    if timezone.is_naive(first.block_time):
        raise PaymentHold("TRON finalized block timestamp is not timezone-aware")

    return {
        "finalized": True,
        "order_id": int(invoice.order_id),
        "network": invoice.network,
        "tx_hash": normalized,
        "sender": verified_sender,
        "recipient": first.recipient,
        "amount_atomic": first.amount_sun,
        "block_timestamp": first.block_time,
        "backend": _BACKEND,
    }
