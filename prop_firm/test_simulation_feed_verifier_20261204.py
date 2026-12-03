"""Pure cryptographic contract tests for the MojProp quote boundary."""
import base64
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from prop_firm.simulation_feed import (
    Ed25519FeedVerifier, FeedVerificationError, SignedQuoteEnvelope,
    TrustedProviderKey, VerifiedQuote,
)

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
NOW_TEXT = NOW.isoformat()


class TestFeedVerifier(unittest.TestCase):
    def setUp(self):
        self.private = Ed25519PrivateKey.generate()
        public = self.private.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self.trusted = TrustedProviderKey(
            provider_id="provider-fixture", key_id="key-fixture-1",
            public_key_b64=base64.b64encode(public).decode("ascii"),
            license_reference="license-fixture", licensed_symbols=("EURUSD",),
            valid_from=(NOW - timedelta(days=1)).isoformat(),
            valid_until=(NOW + timedelta(days=1)).isoformat(),
        )
        self.verifier = Ed25519FeedVerifier((self.trusted,), first_sequence=10)

    def envelope(self, **changes):
        values = dict(
            provider_id="provider-fixture", key_id="key-fixture-1",
            license_reference="license-fixture", symbol="EURUSD",
            bid="1.10000", ask="1.10010", observed_at=NOW.isoformat(),
            sequence=10, issued_at=(NOW - timedelta(seconds=1)).isoformat(),
            expires_at=(NOW + timedelta(seconds=30)).isoformat(),
            previous_digest=None, signature_b64="",
        )
        values.update(changes)
        unsigned = SignedQuoteEnvelope(**values)
        if not values["signature_b64"]:
            values["signature_b64"] = base64.b64encode(
                self.private.sign(unsigned.canonical_payload())
            ).decode("ascii")
        return SignedQuoteEnvelope(**values)

    def test_valid_signature_returns_verified_quote_and_advances_chain(self):
        result = self.verifier.verify(self.envelope(), now=NOW_TEXT)
        self.assertIsInstance(result, VerifiedQuote)
        self.assertEqual(result.provider_id, "provider-fixture")
        self.assertEqual(result.bid, Decimal("1.10000"))
        self.assertEqual(result.sequence, 10)
        self.assertEqual(len(result.envelope_digest), 64)

    def test_verified_quote_cannot_be_forged_by_direct_construction(self):
        with self.assertRaisesRegex(ValueError, "created by Ed25519FeedVerifier"):
            VerifiedQuote(
                provider_id="provider-fixture", key_id="key-fixture-1",
                license_reference="license-fixture", symbol="EURUSD",
                bid=Decimal("1.1"), ask=Decimal("1.1001"),
                observed_at=NOW, sequence=10, envelope_digest="a" * 64,
                previous_digest=None, _verification_token=object(),
            )

    def test_tampered_price_rejected_without_advancing_sequence(self):
        envelope = self.envelope()
        tampered = SignedQuoteEnvelope(**{**envelope.__dict__, "ask": "1.10100"})
        with self.assertRaisesRegex(FeedVerificationError, "signature_invalid"):
            self.verifier.verify(tampered, now=NOW_TEXT)
        self.assertEqual(self.verifier._next_sequence, 10)

    def test_unknown_or_revoked_key_rejected(self):
        unknown = self.envelope(key_id="attacker-key")
        with self.assertRaisesRegex(FeedVerificationError, "key_not_trusted"):
            self.verifier.verify(unknown, now=NOW_TEXT)
        revoked = TrustedProviderKey(**{**self.trusted.__dict__, "revoked": True})
        verifier = Ed25519FeedVerifier((revoked,), first_sequence=10)
        with self.assertRaisesRegex(FeedVerificationError, "key_revoked"):
            verifier.verify(self.envelope(), now=NOW_TEXT)

    def test_wrong_provider_license_or_symbol_rejected(self):
        for changes in (
            {"provider_id": "other"},
            {"license_reference": "other"},
            {"symbol": "BTCUSDT"},
        ):
            with self.subTest(changes=changes):
                with self.assertRaisesRegex(FeedVerificationError, "license_scope"):
                    self.verifier.verify(self.envelope(**changes), now=NOW_TEXT)

    def test_stale_and_expired_envelopes_rejected(self):
        stale = self.envelope(observed_at=(NOW - timedelta(seconds=20)).isoformat())
        with self.assertRaisesRegex(FeedVerificationError, "stale_or_future"):
            self.verifier.verify(stale, now=NOW_TEXT)
        expired = self.envelope(expires_at=(NOW - timedelta(seconds=1)).isoformat())
        with self.assertRaisesRegex(FeedVerificationError, "time_invalid"):
            self.verifier.verify(expired, now=NOW_TEXT)

    def test_sequence_gap_and_replay_rejected(self):
        with self.assertRaisesRegex(FeedVerificationError, "sequence_gap"):
            self.verifier.verify(self.envelope(sequence=11), now=NOW_TEXT)
        first = self.verifier.verify(self.envelope(), now=NOW_TEXT)
        with self.assertRaisesRegex(FeedVerificationError, "sequence_gap"):
            self.verifier.verify(self.envelope(), now=NOW_TEXT)
        second = self.envelope(sequence=11, previous_digest=first.envelope_digest)
        self.assertEqual(self.verifier.verify(second, now=NOW_TEXT).sequence, 11)

    def test_chain_break_rejected(self):
        with self.assertRaisesRegex(FeedVerificationError, "chain_break"):
            self.verifier.verify(self.envelope(previous_digest="a" * 64), now=NOW_TEXT)
        self.assertEqual(self.verifier._next_sequence, 10)

    def test_crossed_and_excessive_spread_rejected(self):
        crossed = self.envelope(bid="1.2", ask="1.1")
        with self.assertRaisesRegex(FeedVerificationError, "crossed_quote"):
            self.verifier.verify(crossed, now=NOW_TEXT)
        wide = self.envelope(bid="1.0", ask="1.2")
        with self.assertRaisesRegex(FeedVerificationError, "spread_outside"):
            self.verifier.verify(wide, now=NOW_TEXT)

    def test_duplicate_trusted_key_id_rejected(self):
        with self.assertRaisesRegex(ValueError, "unique key IDs"):
            Ed25519FeedVerifier((self.trusted, self.trusted), first_sequence=10)

    def test_forged_signature_is_rejected(self):
        with self.assertRaisesRegex(FeedVerificationError, "signature_invalid"):
            self.verifier.verify(
                self.envelope(signature_b64=base64.b64encode(b"x" * 64).decode()),
                now=NOW_TEXT,
            )


    def test_attestation_must_fit_trusted_key_validity_without_state_advance(self):
        key_start = NOW - timedelta(seconds=10)
        key_end = NOW + timedelta(seconds=10)
        trusted = TrustedProviderKey(**{
            **self.trusted.__dict__,
            "valid_from": key_start.isoformat(),
            "valid_until": key_end.isoformat(),
        })
        cases = (
            ("issued_before_key_start", {
                "issued_at": (NOW - timedelta(seconds=11)).isoformat(),
                "expires_at": (NOW + timedelta(seconds=5)).isoformat(),
            }),
            ("issued_at_key_end", {
                "issued_at": key_end.isoformat(),
                "expires_at": (NOW + timedelta(seconds=20)).isoformat(),
            }),
            ("expires_after_key_end", {
                "issued_at": (NOW - timedelta(seconds=1)).isoformat(),
                "expires_at": (key_end + timedelta(seconds=1)).isoformat(),
            }),
        )
        for label, changes in cases:
            with self.subTest(label=label):
                verifier = Ed25519FeedVerifier((trusted,), first_sequence=10)
                with self.assertRaisesRegex(
                    FeedVerificationError, "attestation_outside_key_validity"
                ):
                    verifier.verify(self.envelope(**changes), now=NOW_TEXT)
                self.assertEqual(verifier._next_sequence, 10)
                self.assertIsNone(verifier._last_digest)


if __name__ == "__main__":
    unittest.main()
