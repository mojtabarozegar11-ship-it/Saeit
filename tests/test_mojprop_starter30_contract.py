"""Offline regression contract for the first 30 TRX Moj Prop educational product.

Pure tests: no database, network, customer, external settlement or trading.
"""
import unittest
from pathlib import Path
from decimal import Decimal

from prop_firm.simulation_policy import SIMULATION_POLICY
from scripts.mojprop_starter30 import (
    InvalidJournal, PRODUCT_ID, PRICE_TRX, PRICE_SUN,
    assess_journal, public_product
)


def journal(amount="1000.00", n=10):
    return [{"session": i, "closing_equity_usd": amount,
             "risk_plan_recorded": True, "reflection_recorded": True}
            for i in range(1, n + 1)]


class Starter30ContractTests(unittest.TestCase):
    def test_id_is_stable(self):
        self.assertEqual(PRODUCT_ID, "MOJPROP-STARTER30")

    def test_price_trx_is_exact(self):
        self.assertEqual(PRICE_TRX, 30)

    def test_price_uses_integer_sun(self):
        self.assertEqual(PRICE_SUN, 30_000_000)

    def test_no_checkout_or_charge_claim(self):
        self.assertFalse(public_product()["automatic_checkout"])
        self.assertFalse(public_product()["charge_approved"])

    def test_no_real_funding_or_brokerage(self):
        product = public_product()
        for key in (
            "funded_account", "virtual_principal_withdrawable",
            "live_broker_profit_sharing", "broker_account", "investment_service",
        ):
            self.assertIs(product[key], False, key)

    def test_simulation_v2_company_funded_reward_terms_are_explicit_but_closed(self):
        product = public_product()
        self.assertEqual(product["payout_mode"], "real_performance_reward")
        self.assertEqual(product["payout_mode"], SIMULATION_POLICY.payout_mode)
        self.assertTrue(product["real_performance_reward"])
        self.assertEqual(product["trader_eligible_profit_share_percent"], "100")
        self.assertEqual(product["company_eligible_profit_share_percent"], "0")
        self.assertEqual(
            Decimal(product["minimum_payout_request_usd"]),
            SIMULATION_POLICY.minimum_payout_request_usd,
        )
        self.assertEqual(
            product["first_payout_min_activity_days"],
            SIMULATION_POLICY.first_payout_min_activity_days,
        )
        self.assertEqual(
            product["subsequent_payout_interval_days"],
            SIMULATION_POLICY.subsequent_payout_interval_days,
        )
        self.assertTrue(product["transfer_network_fees_paid_by_company"])
        self.assertTrue(product["entry_fee_refund_with_first_successful_profit_withdrawal"])
        self.assertFalse(product["reward_settlement_available_for_new_enrolment"])
        self.assertFalse(product["new_enrolment_available"])

    def test_release_contract_does_not_deny_the_canonical_v2_reward(self):
        path = Path(__file__).resolve().parents[1] / "docs/mojprop/starter30-first-product-release.md"
        contract = path.read_text(encoding="utf-8").lower()
        self.assertIn("2026-11-21/simulation-v2", contract)
        self.assertIn("100% of independently verified eligible trader-earned", contract)
        self.assertIn("simulated net profit", contract)
        self.assertIn("company-funded", contract)
        self.assertIn("reward reserve", contract)
        self.assertNotIn("cash payout, prize", contract)
        settlement = (
            Path(__file__).resolve().parents[1]
            / "docs/mojprop/starter30-native-trx-settlement-gates.md"
        ).read_text(encoding="utf-8").lower()
        self.assertIn("distinct from the 30 trx entry payment", settlement)
        self.assertIn("company-controlled reward reserve", settlement)
        self.assertIn("pending liability", settlement)
        self.assertIn("separate financial flows", settlement)

    def test_manual_request_only(self):
        self.assertEqual(public_product()["availability"],
                         "request_only_until_legal_payment_and_delivery_proof")

    def test_has_concrete_deliverables(self):
        product = public_product()
        self.assertEqual(len(product["deliverables"]), 3)
        self.assertEqual(product["simulation_reference_usd"], "1000.00")
        self.assertEqual(product["challenge_duration_days"], 60)
        self.assertEqual(product["daily_loss_limit_percent"], "6.00")
        self.assertEqual(product["max_risk_per_trade_percent"], "3.00")
        self.assertEqual(product["max_open_position_risk_percent"], "4.00")
        self.assertEqual(product["best_day_profit_cap_percent"], "50.00")

    def test_stable_single_agent(self):
        self.assertEqual(public_product()["operator"], "mojtaba.bot.ai")

    def test_completed_risk_compliant_educational_log(self):
        result = assess_journal(journal())
        self.assertEqual(result["status"], "completed_educational_review")
        self.assertEqual(result["rule_breaches"], [])
        self.assertEqual(result["documented_sessions"], 10)

    def test_short_log_is_not_completed(self):
        self.assertEqual(assess_journal(journal(n=9))["status"], "incomplete_training")

    def test_no_sessions_denied(self):
        with self.assertRaises(InvalidJournal):
            assess_journal([])

    def test_eleven_sessions_denied(self):
        with self.assertRaises(InvalidJournal):
            assess_journal(journal(n=11))

    def test_tuple_denied(self):
        with self.assertRaises(InvalidJournal):
            assess_journal(tuple(journal()))

    def test_missing_field_denied(self):
        rows = journal()
        del rows[0]["reflection_recorded"]
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_unexpected_field_denied(self):
        rows = journal()
        rows[0]["paid"] = True
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_reordered_session_denied(self):
        rows = journal()
        rows[1]["session"] = 3
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_bool_session_denied(self):
        rows = journal()
        rows[0]["session"] = True
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_non_boolean_flag_denied(self):
        rows = journal()
        rows[0]["risk_plan_recorded"] = "yes"
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_float_money_denied(self):
        rows = journal()
        rows[0]["closing_equity_usd"] = 100.00
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_negative_money_denied(self):
        rows = journal("-1")
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_exponent_money_denied(self):
        rows = journal("1e2")
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_nan_money_denied(self):
        rows = journal("NaN")
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_infinity_money_denied(self):
        rows = journal("Infinity")
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_high_precision_denied(self):
        rows = journal("100.001")
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_amount_with_space_denied(self):
        rows = journal(" 100.00")
        with self.assertRaises(InvalidJournal):
            assess_journal(rows)

    def test_exact_daily_loss_limit_is_allowed(self):
        rows = journal()
        rows[0]["closing_equity_usd"] = "940.00"
        for row in rows[1:]:
            row["closing_equity_usd"] = "940.00"
        self.assertEqual(assess_journal(rows)["rule_breaches"], [])

    def test_above_daily_loss_limit_is_flagged(self):
        rows = journal()
        rows[0]["closing_equity_usd"] = "939.99"
        for row in rows[1:]:
            row["closing_equity_usd"] = "939.99"
        result = assess_journal(rows)
        self.assertIn({"session": 1, "rule": "daily_loss"}, result["rule_breaches"])
        self.assertEqual(result["status"], "completed_needs_coaching")

    def test_peak_drawdown_is_flagged(self):
        rows = journal()
        for i, amount in enumerate(["1000", "990", "980", "970", "960", "950", "939", "939", "939", "939"]):
            rows[i]["closing_equity_usd"] = amount
        result = assess_journal(rows)
        self.assertIn({"session": 7, "rule": "overall_peak_drawdown"}, result["rule_breaches"])

    def test_journal_missing_reflection_is_flagged(self):
        rows = journal()
        rows[3]["reflection_recorded"] = False
        result = assess_journal(rows)
        self.assertIn({"session": 4, "rule": "reflection_missing"}, result["rule_breaches"])
        self.assertEqual(result["documented_sessions"], 9)

    def test_journal_missing_plan_is_flagged(self):
        rows = journal()
        rows[0]["risk_plan_recorded"] = False
        result = assess_journal(rows)
        self.assertIn({"session": 1, "rule": "risk_plan_missing"}, result["rule_breaches"])

    def test_no_real_trade_or_payment_or_funding_from_completion(self):
        result = assess_journal(journal())
        self.assertIs(result["funded_account_earned"], False)
        self.assertIs(result["payment_recorded"], False)
        self.assertIs(result["trades_executed"], False)

    def test_zero_balance_is_risk_breach_not_exception(self):
        result = assess_journal(journal("0.00"))
        self.assertIn({"session": 1, "rule": "daily_loss"}, result["rule_breaches"])

    def test_public_contract_is_serializable(self):
        import json
        self.assertEqual(json.loads(json.dumps(public_product()))["price_sun"], 30_000_000)


if __name__ == "__main__":
    unittest.main()
