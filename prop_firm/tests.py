"""Database isolation contract for all eleven explicit MOJ PROP models."""
from django.contrib.auth import get_user_model

from config.mojprop_db_router import (
    ISOLATED_MODEL_LABELS,
    MOJPROP_DB_ALIAS,
    MojPropDatabaseRouter,
)
from .models import (
    PropSimulationAccount,
    PropSimulationEvent,
    PropSimulationIdentity,
    PropSimulationInvoiceOwner,
    PropSimulationLoginChallenge,
    PropSimulationPayment,
    PropSimulationPayoutCommitment,
    PropSimulationStageTransition,
    PropSimulationWalletProofNonce,
    PropSimulationRateLimitBucket,
    PropSimulationFeedCursor,
)


ISOLATED_MODELS = (
    PropSimulationIdentity,
    PropSimulationInvoiceOwner,
    PropSimulationAccount,
    PropSimulationLoginChallenge,
    PropSimulationEvent,
    PropSimulationPayment,
    PropSimulationPayoutCommitment,
    PropSimulationStageTransition,
    PropSimulationWalletProofNonce,
    PropSimulationRateLimitBucket,
    PropSimulationFeedCursor,
)


def test_exactly_eleven_models_are_isolated():
    labels = {model._meta.label_lower for model in ISOLATED_MODELS}
    assert len(labels) == 10
    assert labels == set(ISOLATED_MODEL_LABELS)


def test_isolated_models_have_no_auth_user_relation():
    user_model = get_user_model()
    for model in ISOLATED_MODELS:
        assert all(
            not (
                field.is_relation
                and getattr(field.remote_field, "model", None) is user_model
            )
            for field in model._meta.get_fields()
        ), model._meta.label_lower


def test_router_allows_only_isolated_models_on_mojprop():
    router = MojPropDatabaseRouter()
    for model in ISOLATED_MODELS:
        label = model._meta.model_name
        assert router.db_for_read(model) == MOJPROP_DB_ALIAS
        assert router.db_for_write(model) == MOJPROP_DB_ALIAS
        assert router.allow_migrate(MOJPROP_DB_ALIAS, "prop_firm", label) is True
        assert router.allow_migrate("default", "prop_firm", label) is False
    assert router.allow_migrate(MOJPROP_DB_ALIAS, "auth", "user") is False
    assert router.allow_migrate(MOJPROP_DB_ALIAS, "prop_firm", "unknownmodel") is False
    assert router.db_for_read(get_user_model()) is None
    assert router.db_for_write(get_user_model()) is None


def test_isolated_relations_cannot_cross_into_auth_database():
    router = MojPropDatabaseRouter()
    user = get_user_model()()
    for model in ISOLATED_MODELS:
        obj = model()
        assert router.allow_relation(obj, user) is False
        assert router.allow_relation(user, obj) is False
        assert router.allow_relation(obj, PropSimulationIdentity()) is True


def test_simulation_policy_contains_canonical_commercial_contract():
    from .simulation_policy import SIMULATION_POLICY

    assert SIMULATION_POLICY.account_mode == "simulated"
    assert SIMULATION_POLICY.real_orders_enabled is False
    assert SIMULATION_POLICY.starting_balance_usd == 1000
    assert SIMULATION_POLICY.challenge_window_days == 60
    assert SIMULATION_POLICY.daily_loss_limit_pct == 6
    assert SIMULATION_POLICY.max_risk_per_trade_pct == 3
    assert SIMULATION_POLICY.max_open_risk_pct == 4
    assert SIMULATION_POLICY.entry_fee_trx == 30
    assert SIMULATION_POLICY.retry_fee_trx == 18
    assert SIMULATION_POLICY.retry_discount_pct == 40


def test_starter30_settlement_source_requires_verified_wallet_binding():
    import inspect
    from prop_firm.starter30_live import _settle_verified_invoice

    source = inspect.getsource(_settle_verified_invoice)
    assert "wallet_proof_verified_at" in source
    assert "wallet_proof_sender_hex41" in source
    assert "sending wallet ownership has not been cryptographically verified" in source


def test_starter30_invoice_issuance_fails_closed_after_preflight_before_identity_writes():
    import pytest
    from unittest.mock import patch
    from django.test import override_settings
    from prop_firm.starter30_live import (
        Starter30PaymentRejected,
        issue_invoice,
    )

    release = {
        "MPW_MOJPROP_DB_ALIAS_ENABLED": True,
        "MPW_MOJPROP_DEPLOYMENT_ENV": "production",
        "MPW_MOJPROP_PRODUCTION_RELEASE_APPROVED": True,
        "MPW_MOJPROP_TRX_RELEASE_ENABLED": True,
        "MPW_MOJPROP_TRX_RPC_ATTESTED": True,
        "MPW_MOJPROP_SELLER_ELIGIBILITY_VERIFIED": True,
        "MPW_MOJPROP_INVOICE_CUSTODY_VERIFIED": True,
        "MPW_MOJPROP_REWARD_RESERVE_VERIFIED": True,
        "MPW_MOJPROP_REWARD_SETTLEMENT_RAIL_VERIFIED": True,
        "MPW_MOJPROP_DELIVERY_RECOVERY_VERIFIED": True,
    }
    with override_settings(**release), patch(
        "prop_firm.starter30_live.verify_pre_invoice_configuration"
    ) as preflight, patch(
        "prop_firm.starter30_live.normalize_email"
    ) as normalize, patch(
        "prop_firm.starter30_live.PropSimulationIdentity.objects"
    ) as identities:
        with pytest.raises(Starter30PaymentRejected, match="connect your TRON wallet"):
            issue_invoice(
                email="buyer@example.com",
                payer_address="",
                terms_accepted=True,
            )
    preflight.assert_called_once_with()
    normalize.assert_not_called()
    identities.using.assert_not_called()