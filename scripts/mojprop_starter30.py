"""Moj Prop Starter 30: deterministic commercial prop-challenge scorecard.

The 30 TRX label is the configured challenge price for the future verified checkout. This module
does not invoice, debit wallets, enrol users, place trades or issue funded accounts.
A $1,000 virtual reference balance here is simulated bookkeeping only.
"""
from __future__ import annotations

import re
from decimal import Decimal

from prop_firm.simulation_policy import SIMULATION_POLICY

PRODUCT_ID = "MOJPROP-STARTER30"
PRICE_TRX = 30
PRICE_SUN = 30_000_000
REFERENCE_BALANCE_USD = Decimal("1000.00")
SESSIONS_REQUIRED = 10
MAX_DAILY_LOSS_PERCENT = Decimal("6.00")
MAX_PEAK_DRAWDOWN_PERCENT = Decimal("6.00")  # coaching alert, not a published total-loss promise
_AMOUNT = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.[0-9]{1,2})?\Z")


class InvalidJournal(ValueError):
    """Invalid challenge record; do not issue a pass or reward decision."""


def public_product() -> dict:
    """Commercial product specification only; no public wallet or checkout is enabled."""
    return {
        "code": PRODUCT_ID,
        "title": "Moj Prop Starter 30 — simulated challenge with conditional company-funded performance reward",
        "product_type": "prop_challenge",
        "commercial_product": True,
        "education_only": False,
        "commercial_stage": "prelaunch_until_legal_payment_and_delivery_proof",
        "indicative_price_trx": PRICE_TRX,
        "price_sun": PRICE_SUN,
        "simulation_reference_usd": "1000.00",
        "virtual_capital_usd": "1000.00",
        "challenge_duration_days": 60,
        "sessions_required": SESSIONS_REQUIRED,
        "daily_loss_limit_percent": str(MAX_DAILY_LOSS_PERCENT),
        "max_risk_per_trade_percent": "3.00",
        "max_open_position_risk_percent": "4.00",
        "best_day_profit_cap_percent": "50.00",
        "journal_peak_drawdown_alert_percent": str(MAX_PEAK_DRAWDOWN_PERCENT),
        "deliverables": [
            "60-day simulated challenge journal and scorecard",
            "Risk-limit and rule-breach report",
            "Individual written educational recommendations after review",
        ],
        "funded_account": False,
        "virtual_principal_withdrawable": False,
        "broker_account": False,
        "live_broker_profit_sharing": False,
        "payout_mode": SIMULATION_POLICY.payout_mode,
        "real_performance_reward": True,
        "trader_eligible_profit_share_percent": str(SIMULATION_POLICY.trader_eligible_profit_share_pct),
        "company_eligible_profit_share_percent": str(SIMULATION_POLICY.company_eligible_profit_share_pct),
        "first_payout_min_activity_days": SIMULATION_POLICY.first_payout_min_activity_days,
        "subsequent_payout_interval_days": SIMULATION_POLICY.subsequent_payout_interval_days,
        "minimum_payout_request_usd": str(SIMULATION_POLICY.minimum_payout_request_usd),
        "transfer_network_fees_paid_by_company": SIMULATION_POLICY.transfer_network_fees_paid_by_company,
        "entry_fee_refund_with_first_successful_profit_withdrawal": SIMULATION_POLICY.entry_fee_refund_with_first_successful_profit_withdrawal,
        "reward_settlement_available_for_new_enrolment": False,
        "new_enrolment_available": False,
        "no_profit_or_pass_guarantee": True,
        "investment_service": False,
        "automatic_checkout": False,
        "charge_approved": False,
        "operator": "mojtaba.bot.ai",
        "availability": "request_only_until_legal_payment_and_delivery_proof",
    }


def _money(value: object) -> Decimal:
    # Reject floats (rounding ambiguity), negatives, exponential notation,
    # NaN, Infinity and extraneous controls.
    if type(value) is not str or _AMOUNT.fullmatch(value) is None:
        raise InvalidJournal("closing_equity_usd must be a decimal string (0..999999.99)")
    amount = Decimal(value)
    if not amount.is_finite():
        raise InvalidJournal("nonfinite closing equity")
    return amount


def assess_journal(sessions: object) -> dict:
    """Score a bounded challenge record within the 60-day simulated challenge window.

    This is a simulated challenge record, NEVER proof of a live trade, eligibility for
    funding, brokerage performance or a paid settlement. Do not upload private
    broker credentials or personal financial records.
    """
    if type(sessions) is not list or not 1 <= len(sessions) <= SESSIONS_REQUIRED:
        raise InvalidJournal("require 1 through 10 consecutive journal entries")
    previous = REFERENCE_BALANCE_USD
    peak = REFERENCE_BALANCE_USD
    breaches: list[dict] = []
    documented = 0
    for index, row in enumerate(sessions, 1):
        if type(row) is not dict or set(row) != {
            "session", "closing_equity_usd", "risk_plan_recorded", "reflection_recorded"
        }:
            raise InvalidJournal("invalid or ambiguous journal fields")
        if type(row["session"]) is not int or row["session"] != index:
            raise InvalidJournal("session identifiers must be consecutive integers")
        if type(row["risk_plan_recorded"]) is not bool or type(row["reflection_recorded"]) is not bool:
            raise InvalidJournal("recorded flags must be explicit booleans")
        equity = _money(row["closing_equity_usd"])
        if row["risk_plan_recorded"] and row["reflection_recorded"]:
            documented += 1
        daily_loss = max(Decimal("0"), (previous - equity) * Decimal("100") / previous) if previous > 0 else Decimal("100")
        overall_dd = max(Decimal("0"), (peak - equity) * Decimal("100") / peak)
        if daily_loss > MAX_DAILY_LOSS_PERCENT:
            breaches.append({"session": index, "rule": "daily_loss"})
        if overall_dd > MAX_PEAK_DRAWDOWN_PERCENT:
            breaches.append({"session": index, "rule": "overall_peak_drawdown"})
        if not row["risk_plan_recorded"]:
            breaches.append({"session": index, "rule": "risk_plan_missing"})
        if not row["reflection_recorded"]:
            breaches.append({"session": index, "rule": "reflection_missing"})
        peak = max(peak, equity)
        previous = equity
    if len(sessions) < SESSIONS_REQUIRED:
        status = "incomplete_training"
    elif breaches:
        status = "completed_needs_coaching"
    else:
        status = "completed_educational_review"
    return {
        "schema": "mojprop.starter30.education.v1",
        "product_id": PRODUCT_ID,
        "status": status,
        "sessions_recorded": len(sessions),
        "sessions_required": SESSIONS_REQUIRED,
        "documented_sessions": documented,
        "closing_simulated_equity_usd": str(previous.quantize(Decimal("0.01"))),
        "rule_breaches": breaches,
        "funded_account_earned": False,
        "payment_recorded": False,
        "trades_executed": False,
        "not_financial_advice": True,
    }
