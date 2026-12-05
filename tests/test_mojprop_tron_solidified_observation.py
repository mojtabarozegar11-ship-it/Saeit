"""Paired finalized RPC evidence preserves transaction body separately from receipt."""
from __future__ import annotations

import unittest
from unittest.mock import patch

from services.mpw_tron_independent_solidified_rpc import (
    RpcProvider,
    query_solidified_observation,
    query_solidified_transfer,
)

TXID = "a" * 64
OWNER_HEX = "41" + "1" * 40
PAYER_HEX = "41" + "2" * 40
MEMO = "MOJPROP1-" + "A" * 43


class SolidifiedObservationTests(unittest.TestCase):
    def setUp(self):
        self.provider = RpcProvider(
            source_id="provider-a",
            operator_id="operator-a",
            endpoint="https://rpc-a.example.com",
        )
        self.body = {
            "txID": TXID,
            "raw_data": {
                "timestamp": 1_800_000_000_000,
                "data": MEMO.encode("utf-8").hex(),
                "contract": [{
                    "type": "TransferContract",
                    "parameter": {"value": {
                        "owner_address": PAYER_HEX,
                        "to_address": OWNER_HEX,
                        "amount": 30_000_000,
                    }},
                }],
            },
            "ret": [{"contractRet": "SUCCESS"}],
        }
        self.receipt = {
            "id": TXID,
            "blockNumber": 900,
            "blockTimeStamp": 1_800_000_000_000,
            "receipt": {"result": "SUCCESS"},
        }

    def transport(self, provider, path, txid, transport=None):
        if path.endswith("gettransactionbyid"):
            return self.body
        if path.endswith("gettransactioninfobyid"):
            return self.receipt
        raise AssertionError("unexpected RPC path")

    def test_observation_retains_exact_body_and_receipt_as_separate_objects(self):
        with patch(
            "services.mpw_tron_independent_solidified_rpc._post",
            side_effect=self.transport,
        ):
            result = query_solidified_observation(self.provider, TXID)
        self.assertIs(result.transaction_body, self.body)
        self.assertIs(result.receipt, self.receipt)
        self.assertEqual(result.transaction_body["raw_data"]["data"], MEMO.encode().hex())
        self.assertEqual(result.transfer.tx_hash, TXID)
        self.assertTrue(result.transfer.solidified)

    def test_legacy_api_still_returns_parsed_transfer(self):
        with patch(
            "services.mpw_tron_independent_solidified_rpc._post",
            side_effect=self.transport,
        ):
            result = query_solidified_transfer(self.provider, TXID)
        self.assertEqual(result.tx_hash, TXID)
        self.assertTrue(result.execution_success)

    def test_receipt_is_not_substituted_for_transaction_body(self):
        def receipt_only(provider, path, txid, transport=None):
            if path.endswith("gettransactionbyid"):
                return self.receipt
            return self.receipt
        with patch(
            "services.mpw_tron_independent_solidified_rpc._post",
            side_effect=receipt_only,
        ):
            from services.mpw_trx_walletless_core import PaymentHold
            with self.assertRaises(PaymentHold):
                query_solidified_observation(self.provider, TXID)


if __name__ == "__main__":
    unittest.main()
