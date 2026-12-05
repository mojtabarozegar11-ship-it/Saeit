"""Strict isolated tests for invoice-bound TRON Memo parsing."""
from __future__ import annotations

import unittest

from services.mojprop_tron_memo import (
    MojPropMemoRejected,
    issue_invoice_memo_token,
    verify_invoice_memo,
    verify_two_provider_invoice_memo,
)


class MojPropMemoTests(unittest.TestCase):
    def setUp(self):
        self.token = "MOJPROP1-" + "A" * 43
        self.body = {"txID": "a" * 64, "raw_data": {"data": self.token.encode().hex()}}

    def test_server_token_has_expected_high_entropy_shape(self):
        token = issue_invoice_memo_token()
        self.assertRegex(token, r"^MOJPROP1-[A-Za-z0-9_-]{43}$")
        self.assertNotEqual(token, issue_invoice_memo_token())

    def test_exact_invoice_memo_is_accepted(self):
        self.assertEqual(verify_invoice_memo(self.body, self.token), self.token.encode())

    def test_two_independent_bodies_must_match(self):
        other = {"txID": "b" * 64, "raw_data": {"data": self.token.encode().hex()}}
        self.assertEqual(
            verify_two_provider_invoice_memo(self.body, other, self.token),
            self.token.encode(),
        )

    def test_missing_raw_data_rejected(self):
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo({}, self.token)

    def test_missing_memo_rejected(self):
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo({"raw_data": {}}, self.token)

    def test_empty_memo_rejected(self):
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo({"raw_data": {"data": ""}}, self.token)

    def test_odd_length_hex_rejected(self):
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo({"raw_data": {"data": "abc"}}, self.token)

    def test_non_hex_rejected(self):
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo({"raw_data": {"data": "zz"}}, self.token)

    def test_invalid_utf8_rejected(self):
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo({"raw_data": {"data": "ff"}}, self.token)

    def test_wrong_invoice_token_rejected(self):
        wrong = "MOJPROP1-" + "B" * 43
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo(self.body, wrong)

    def test_noncanonical_server_token_rejected(self):
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo(self.body, "buyer supplied")

    def test_browser_or_none_token_rejected(self):
        for token in (None, b"abc", ""):
            with self.subTest(token=token):
                with self.assertRaises(MojPropMemoRejected):
                    verify_invoice_memo(self.body, token)

    def test_provider_disagreement_rejected(self):
        other = {"txID": "b" * 64, "raw_data": {"data": ("MOJPROP1-" + "B" * 43).encode().hex()}}
        with self.assertRaises(MojPropMemoRejected):
            verify_two_provider_invoice_memo(self.body, other, self.token)

    def test_receipt_response_without_transaction_body_is_rejected(self):
        # /walletsolidity/gettransactioninfobyid returns an execution receipt
        # (id, blockNumber, blockTimeStamp, receipt, logs), not raw_data.data.
        receipt = {
            "id": "a" * 64,
            "blockNumber": 123,
            "blockTimeStamp": 1_800_000_000_000,
            "receipt": {"result": "SUCCESS"},
            "log": [],
        }
        with self.assertRaises(MojPropMemoRejected):
            verify_invoice_memo(receipt, self.token)


if __name__ == "__main__":
    unittest.main()
