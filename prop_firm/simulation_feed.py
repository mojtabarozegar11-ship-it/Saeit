"""Cryptographic boundary for provider-attested MojProp simulation quotes.

No network client, Django writes, account selection, engine runner or payout
integration is included. The trusted server-side caller must supply a
separately approved provider-key registry. Boolean claims never authenticate.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import base64
import hashlib
import json
from typing import Iterable, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey


class FeedVerificationError(ValueError):
    """Raised when a provider quote cannot be independently authenticated."""


def _aware(value: str, field: str) -> datetime:
    if type(value) is not str or not value or len(value) > 64:
        raise FeedVerificationError(f"{field}_invalid")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, OverflowError) as exc:
        raise FeedVerificationError(f"{field}_invalid") from exc
    if parsed.utcoffset() is None:
        raise FeedVerificationError(f"{field}_timezone_required")
    return parsed.astimezone(timezone.utc)


def _decimal(value: str, field: str) -> Decimal:
    if type(value) is not str or not value or len(value) > 64:
        raise FeedVerificationError(f"{field}_invalid")
    try:
        parsed = Decimal(value)
    except (InvalidOperation, ValueError) as exc:
        raise FeedVerificationError(f"{field}_invalid") from exc
    if not parsed.is_finite() or parsed <= 0:
        raise FeedVerificationError(f"{field}_must_be_positive_finite")
    if len(parsed.as_tuple().digits) > 38 or abs(parsed.as_tuple().exponent) > 18:
        raise FeedVerificationError(f"{field}_precision_exceeded")
    return parsed


def _canonical_decimal(value: Decimal) -> str:
    text = format(value, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if value.is_zero() else text


@dataclass(frozen=True)
class TrustedProviderKey:
    """Public trust material provisioned by an independently approved operator."""
    provider_id: str
    key_id: str
    public_key_b64: str
    license_reference: str
    licensed_symbols: tuple[str, ...]
    valid_from: str
    valid_until: str
    revoked: bool = False


@dataclass(frozen=True)
class SignedQuoteEnvelope:
    provider_id: str
    key_id: str
    license_reference: str
    symbol: str
    bid: str
    ask: str
    observed_at: str
    sequence: int
    issued_at: str
    expires_at: str
    previous_digest: Optional[str]
    signature_b64: str

    def canonical_payload(self) -> bytes:
        if type(self.sequence) is not int or self.sequence < 0:
            raise FeedVerificationError("sequence_invalid")
        fields = (
            self.provider_id, self.key_id, self.license_reference, self.symbol,
            self.issued_at, self.expires_at, self.observed_at,
        )
        if any(type(item) is not str or not item or len(item) > 160 for item in fields):
            raise FeedVerificationError("envelope_identity_field_invalid")
        if self.previous_digest is not None and (
            type(self.previous_digest) is not str
            or len(self.previous_digest) != 64
            or any(c not in "0123456789abcdef" for c in self.previous_digest)
        ):
            raise FeedVerificationError("previous_digest_invalid")
        # Canonicalization validates representation only. Market semantics,
        # including crossed bid/ask, are checked after signature verification.
        bid = _decimal(self.bid, "bid")
        ask = _decimal(self.ask, "ask")
        body = {
            "provider_id": self.provider_id, "key_id": self.key_id,
            "license_reference": self.license_reference, "symbol": self.symbol,
            "bid": _canonical_decimal(bid), "ask": _canonical_decimal(ask),
            "observed_at": self.observed_at, "sequence": self.sequence,
            "issued_at": self.issued_at, "expires_at": self.expires_at,
            "previous_digest": self.previous_digest,
        }
        return json.dumps(
            body, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
            allow_nan=False,
        ).encode("ascii")


_VERIFIED_QUOTE_TOKEN = object()


@dataclass(frozen=True)
class VerifiedQuote:
    provider_id: str
    key_id: str
    license_reference: str
    symbol: str
    bid: Decimal
    ask: Decimal
    observed_at: datetime
    sequence: int
    envelope_digest: str
    previous_digest: Optional[str]
    _verification_token: object = field(repr=False, compare=False)

    def __post_init__(self):
        if self._verification_token is not _VERIFIED_QUOTE_TOKEN:
            raise ValueError("VerifiedQuote must be created by Ed25519FeedVerifier")


class Ed25519FeedVerifier:
    """Stateful, fail-closed verifier for one provider stream.

    Trusted keys must come from a separately reviewed server-side trust
    registry, never from a customer request. State advances only after every
    signature, license, time, sequence, chain and price check succeeds.
    """

    def __init__(
        self, trusted_keys: Iterable[TrustedProviderKey], *, first_sequence: int,
        max_quote_age_seconds: int = 5, max_future_skew_seconds: int = 1,
        max_envelope_bytes: int = 8192,
        max_spread_pct: Decimal = Decimal("5"),
    ):
        if type(first_sequence) is not int or first_sequence < 0:
            raise ValueError("first_sequence must be a nonnegative integer")
        if type(max_quote_age_seconds) is not int or max_quote_age_seconds < 1:
            raise ValueError("max_quote_age_seconds must be positive")
        if type(max_future_skew_seconds) is not int or max_future_skew_seconds < 0:
            raise ValueError("max_future_skew_seconds must be nonnegative")
        if type(max_envelope_bytes) is not int or not 256 <= max_envelope_bytes <= 65536:
            raise ValueError("max_envelope_bytes is outside the safe bound")
        if not isinstance(max_spread_pct, Decimal) or not max_spread_pct.is_finite() or max_spread_pct <= 0:
            raise ValueError("max_spread_pct must be a positive Decimal")
        keys = {}
        for item in trusted_keys:
            if not isinstance(item, TrustedProviderKey) or not item.key_id or item.key_id in keys:
                raise ValueError("trusted provider keys must have unique key IDs")
            keys[item.key_id] = item
        self._keys = keys
        self._next_sequence = first_sequence
        self._last_digest = None
        self._max_age = timedelta(seconds=max_quote_age_seconds)
        self._future_skew = timedelta(seconds=max_future_skew_seconds)
        self._max_bytes = max_envelope_bytes
        self._max_spread_pct = max_spread_pct

    def verify(self, envelope: SignedQuoteEnvelope, *, now: str) -> VerifiedQuote:
        if not isinstance(envelope, SignedQuoteEnvelope):
            raise FeedVerificationError("signed_quote_envelope_required")
        payload = envelope.canonical_payload()
        if len(payload) > self._max_bytes:
            raise FeedVerificationError("envelope_too_large")
        key = self._keys.get(envelope.key_id)
        if key is None:
            raise FeedVerificationError("provider_key_not_trusted")
        if key.revoked:
            raise FeedVerificationError("provider_key_revoked")
        if (
            envelope.provider_id != key.provider_id
            or envelope.license_reference != key.license_reference
            or envelope.symbol not in key.licensed_symbols
        ):
            raise FeedVerificationError("provider_license_scope_mismatch")

        current = _aware(now, "now")
        observed = _aware(envelope.observed_at, "observed_at")
        issued = _aware(envelope.issued_at, "issued_at")
        expires = _aware(envelope.expires_at, "expires_at")
        key_start = _aware(key.valid_from, "key_valid_from")
        key_end = _aware(key.valid_until, "key_valid_until")
        if not key_start <= current < key_end:
            raise FeedVerificationError("provider_key_outside_validity")
        if not key_start <= issued < key_end or expires > key_end:
            raise FeedVerificationError("attestation_outside_key_validity")
        if issued > current + self._future_skew or expires <= current or expires <= issued:
            raise FeedVerificationError("attestation_time_invalid")
        if expires - issued > timedelta(minutes=5):
            raise FeedVerificationError("attestation_ttl_exceeded")
        if observed > current + self._future_skew or current - observed > self._max_age:
            raise FeedVerificationError("quote_stale_or_future")
        if envelope.sequence != self._next_sequence:
            raise FeedVerificationError("quote_sequence_gap_or_replay")
        if envelope.previous_digest != self._last_digest:
            raise FeedVerificationError("quote_chain_break")

        try:
            public_bytes = base64.b64decode(key.public_key_b64, validate=True)
            signature = base64.b64decode(envelope.signature_b64, validate=True)
            if len(public_bytes) != 32 or len(signature) != 64:
                raise ValueError("invalid Ed25519 key or signature length")
            Ed25519PublicKey.from_public_bytes(public_bytes).verify(signature, payload)
        except (ValueError, InvalidSignature) as exc:
            raise FeedVerificationError("provider_signature_invalid") from exc

        bid = _decimal(envelope.bid, "bid")
        ask = _decimal(envelope.ask, "ask")
        if ask < bid:
            raise FeedVerificationError("crossed_quote")
        midpoint = (bid + ask) / Decimal("2")
        spread_pct = ((ask - bid) / midpoint) * Decimal("100")
        if spread_pct > self._max_spread_pct:
            raise FeedVerificationError("quote_spread_outside_configured_bound")

        digest = hashlib.sha256(payload).hexdigest()
        verified = VerifiedQuote(
            provider_id=key.provider_id, key_id=key.key_id,
            license_reference=key.license_reference, symbol=envelope.symbol,
            bid=bid, ask=ask, observed_at=observed, sequence=envelope.sequence,
            envelope_digest=digest, previous_digest=envelope.previous_digest,
            _verification_token=_VERIFIED_QUOTE_TOKEN,
        )
        self._next_sequence += 1
        self._last_digest = digest
        return verified
