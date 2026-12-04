"""MojProp-only bridge from independently solidified TRON RPC evidence
to the internal CommerceInvoice settlement evidence contract.

This module is server-side only. It accepts an invoice object loaded by the
settlement service and a transaction hash; it never trusts browser-supplied
sender, recipient, amount, block time, confirmation or provider metadata.
It does not expose a URL, enable a release flag, or broadcast transactions.
"""
from datetime import datetime, timezone
from decimal import Decimal
import re

from django.conf import settings
from django.utils import timezone as django_timezone

from core.models import LedgerEntry
from mpw_commerce.models import CommerceInvoice, CommerceReceipt
from services.mpw_trx_walletless_core import (
    InvoiceIntent,
    PaymentHold,
    verify_two_source_transfer,
)

_TX = re.compile(r"^[0-9a-f]{64}$")
_BACKEND = "tron-mainnet-verified"


def _mojprop_providers():
    """Resolve only owner-configured MojProp providers and merchant bindings."""
    if getattr(settings, "MPW_MOJPROP_TRX_RPC_ATTESTED", False) is not True:
        raise PaymentHold("MojProp RPC independence has not been attested")
    if getattr(settings, "MPW_MOJPROP_TRX_RELEASE_ENABLED", False) is not True:
        raise PaymentHold("MojProp TRON collection release is closed")

    from services.mpw_trx_merchant_binding import MerchantBindingRejected
    from services.mojtaba_tron_owner_receiver import (
        MOJPROP_HOSTS,
        MOJPROP_MERCHANT_ID,
        approved_recipient,
        require_owner_trx_binding,
    )
    receiver = approved_recipient()
    for host in MOJPROP_HOSTS:
        try:
            binding = require_owner_trx_binding(settings, host)
        except MerchantBindingRejected as exc:
            raise PaymentHold("MojProp merchant host/receiver binding is invalid") from exc
        if binding.merchant_id != MOJPROP_MERCHANT_ID or binding.recipient != receiver:
            raise PaymentHold("MojProp merchant host/receiver binding is invalid")

    from services.mpw_tron_independent_solidified_rpc import (
        RpcProvider,
        solidified_head_height,
        verify_distinct_provider_config,
    )
    first = RpcProvider(
        source_id=getattr(settings, "MPW_MOJPROP_RPC_A_SOURCE_ID", ""),
        operator_id=getattr(settings, "MPW_MOJPROP_RPC_A_OPERATOR_ID", ""),
        endpoint=getattr(settings, "MPW_MOJPROP_RPC_A_ENDPOINT", ""),
        api_key=getattr(settings, "MPW_MOJPROP_RPC_A_API_KEY", ""),
    )
    second = RpcProvider(
        source_id=getattr(settings, "MPW_MOJPROP_RPC_B_SOURCE_ID", ""),
        operator_id=getattr(settings, "MPW_MOJPROP_RPC_B_OPERATOR_ID", ""),
        endpoint=getattr(settings, "MPW_MOJPROP_RPC_B_ENDPOINT", ""),
        api_key=getattr(settings, "MPW_MOJPROP_RPC_B_API_KEY", ""),
    )
    verify_distinct_provider_config(first, second)
    now = datetime.now(timezone.utc)
    heads = (
        solidified_head_height(first, now),
        solidified_head_height(second, now),
    )
    if abs(heads[0] - heads[1]) > 100:
        raise PaymentHold("MojProp independent finalized nodes disagree on head range")
    return first, second, receiver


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

    first_provider, second_provider, receiver = _mojprop_providers()
    if invoice.recipient != receiver:
        raise PaymentHold("MojProp invoice receiver differs from owner-approved wallet")

    from services.mpw_tron_independent_solidified_rpc import query_solidified_transfer
    first = query_solidified_transfer(first_provider, normalized)
    second = query_solidified_transfer(second_provider, normalized)
    if first.source_id != first_provider.source_id or second.source_id != second_provider.source_id:
        raise PaymentHold("TRON provider identity does not match pinned configuration")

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
    # TRON Base58 addresses are case-sensitive; do not normalize their case.
    if verified_tx != normalized or verified_sender != invoice.expected_sender:
        raise PaymentHold("Finalized transfer sender does not match signed buyer wallet")
    if django_timezone.is_naive(first.block_time):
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



def settle_mojprop_commerce_invoice(invoice_id, tx_hash):
    """Run the internal atomic settlement path for a MojProp-owned invoice only.

    This is a Python service function, not a URL/view. The shared settlement
    engine remains responsible for its release gate, invoice immutability,
    order/cart tenant match, receipt/ledger uniqueness and atomic fulfillment.
    """
    from mpw_commerce.settlement import SettlementRejected, settle_order_invoice

    if type(invoice_id) is not int or invoice_id <= 0:
        raise SettlementRejected("Invalid MojProp invoice identifier")
    if not CommerceInvoice.objects.filter(pk=invoice_id, site_key="mojprop").exists():
        raise SettlementRejected("MojProp invoice not found")
    return settle_order_invoice(
        invoice_id,
        tx_hash,
        trusted_chain_verifier=verify_mojprop_tron_invoice,
    )
