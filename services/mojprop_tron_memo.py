"""Strict invoice-bound Memo parser for MojProp TRON transaction bodies.

This module is deliberately isolated: it does not fetch RPC data, create invoices,
settle payments, or replace wallet-ownership proof. Callers must supply the
server-persisted invoice token and transaction bodies from two independent,
finalized SolidityNode providers.
"""
from __future__ import annotations

import hmac
import re
import secrets
from collections.abc import Mapping

_TOKEN_RE = re.compile(rb"MOJPROP1-[A-Za-z0-9_-]{43}\\Z")
_HEX_RE = re.compile(r"(?:[0-9a-fA-F]{2})+\\Z")
_PREFIX = "MOJPROP1-"


class MojPropMemoRejected(ValueError):
    """Memo is absent, malformed, non-canonical or not bound to this invoice."""


def issue_invoice_memo_token() -> str:
    """Create a high-entropy server-side token; persist before showing payment data."""
    token = _PREFIX + secrets.token_urlsafe(32)
    encoded = token.encode("ascii")
    if _TOKEN_RE.fullmatch(encoded) is None:
        raise RuntimeError("generated invoice memo token violated its format")
    return token


def _memo_bytes(transaction_body: Mapping) -> bytes:
    if not isinstance(transaction_body, Mapping):
        raise MojPropMemoRejected("missing SolidityNode transaction body")
    raw_data = transaction_body.get("raw_data")
    if not isinstance(raw_data, Mapping):
        raise MojPropMemoRejected("missing raw_data transaction object")
    memo_hex = raw_data.get("data")
    if type(memo_hex) is not str or _HEX_RE.fullmatch(memo_hex) is None:
        raise MojPropMemoRejected("Memo must be non-empty, even-length hexadecimal bytes")
    try:
        memo = bytes.fromhex(memo_hex)
        memo.decode("utf-8", errors="strict")
    except (ValueError, UnicodeDecodeError) as exc:
        raise MojPropMemoRejected("Memo is not valid UTF-8 hexadecimal data") from exc
    return memo


def verify_invoice_memo(transaction_body: Mapping, expected_token: str) -> bytes:
    """Require exact memo bytes equal to the server-persisted invoice token.

    The expected token is trusted server state, never a browser-supplied claim.
    Read Memo from /walletsolidity/gettransactionbyid only; receipt JSON is not
    an accepted input to this function.
    """
    if type(expected_token) is not str:
        raise MojPropMemoRejected("server-persisted invoice token is required")
    expected = expected_token.encode("utf-8")
    if _TOKEN_RE.fullmatch(expected) is None:
        raise MojPropMemoRejected("server-persisted invoice token is malformed")
    observed = _memo_bytes(transaction_body)
    if not hmac.compare_digest(observed, expected):
        raise MojPropMemoRejected("on-chain Memo does not match this invoice")
    return observed


def verify_two_provider_invoice_memo(
    first_transaction_body: Mapping,
    second_transaction_body: Mapping,
    expected_token: str,
) -> bytes:
    """Both independently fetched solidified transaction bodies must match."""
    first = verify_invoice_memo(first_transaction_body, expected_token)
    second = verify_invoice_memo(second_transaction_body, expected_token)
    if not hmac.compare_digest(first, second):
        raise MojPropMemoRejected("independent SolidityNode Memo values disagree")
    return first
