"""Settlement-time defense against ambiguous shared-receiver payer claims.

Invoice issuance serializes new claims through PropSimulationPayerClaim.
This independent historical-window check remains mandatory at settlement
because old invoices predate the claim table and on-chain transfers can arrive
late. It is not a wallet-ownership verifier; TIP-191 proof is checked separately.
Never treat absence of a collision as a buyer signature.
"""
from __future__ import annotations
from config.mojprop_db_router import MOJPROP_DB_ALIAS
from prop_firm.models import PropSimulationPayment


class AmbiguousPayerClaim(ValueError):
    """A public TXID cannot automatically be attributed to this invoice."""


def require_unambiguous_payer_claim(
    *, payment_pk, payer_hex41: str | None, recipient: str, block_time
) -> None:
    """Reject sender/receiver claims with overlapping original invoice windows.

    Even historical EXPIRED or REVIEW rows matter for their original window.
    Never mutate invoices, issue an entitlement, or infer wallet ownership.
    """
    if not payer_hex41:
        raise AmbiguousPayerClaim(
            "payer wallet ownership is unverified; contact support"
        )
    collision = (
        PropSimulationPayment.objects.using(MOJPROP_DB_ALIAS)
        .filter(
            payer_hex41=payer_hex41,
            recipient=recipient,
            issued_at__lte=block_time,
            expires_at__gt=block_time,
        )
        .exclude(pk=payment_pk)
        .exists()
    )
    if collision:
        raise AmbiguousPayerClaim(
            "ambiguous sending-wallet claim; contact support for manual review"
        )
