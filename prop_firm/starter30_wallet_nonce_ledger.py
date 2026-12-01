"""Atomic, isolated replay claims for Starter30 signed wallet challenges.

This adapter is source-only until the isolated MojProp DB migration is applied
and the actual runtime/DB route is independently proven. It stores only the
nonce digest, invoice reference and buyer digest; never the raw nonce/signature.
"""
from __future__ import annotations

import re

from django.db import IntegrityError, transaction

from config.mojprop_db_router import MOJPROP_DB_ALIAS
from prop_firm.models import PropSimulationWalletNonce

_HEX_SHA256 = re.compile(r"[a-f0-9]{64}\\Z")
_INVOICE = re.compile(r"[A-Za-z0-9_-]{8,100}\\Z")


def claim_wallet_proof_nonce_once(
    nonce_digest: str, invoice_ref: str, buyer_digest: str
) -> bool:
    """Atomically claim a nonce digest once across all workers.

    The signed challenge verifier has already checked its ten-minute age and
    invoice/buyer bindings before calling this function. The unique DB
    constraint is the serialization point: one concurrent insert wins and all
    replays fail closed. Integrity errors are treated as a rejected claim;
    connection/schema errors propagate to the caller's fail-closed wrapper.
    """
    if type(nonce_digest) is not str or _HEX_SHA256.fullmatch(nonce_digest) is None:
        raise ValueError("invalid nonce digest")
    if type(buyer_digest) is not str or _HEX_SHA256.fullmatch(buyer_digest) is None:
        raise ValueError("invalid buyer digest")
    if type(invoice_ref) is not str or _INVOICE.fullmatch(invoice_ref) is None:
        raise ValueError("invalid invoice reference")
    try:
        with transaction.atomic(using=MOJPROP_DB_ALIAS):
            PropSimulationWalletNonce.objects.using(MOJPROP_DB_ALIAS).create(
                nonce_digest=nonce_digest,
                invoice_ref=invoice_ref,
                buyer_digest=buyer_digest,
            )
    except IntegrityError:
        return False
    return True
