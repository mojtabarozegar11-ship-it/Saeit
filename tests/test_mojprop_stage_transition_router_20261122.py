from django.test import SimpleTestCase

from config.mojprop_db_router import MOJPROP_DB_ALIAS, MojPropDatabaseRouter
from prop_firm.models import (
    PropSimulationStageTransition,
    PropSimulationWalletProofNonce,
    PropSimulationFeedCursor,
)


class SimulationStageTransitionRouterTests(SimpleTestCase):
    def test_stage_transition_is_read_write_and_migration_routed_to_isolated_alias(self):
        router = MojPropDatabaseRouter()
        self.assertEqual(router.db_for_read(PropSimulationStageTransition), MOJPROP_DB_ALIAS)
        self.assertEqual(router.db_for_write(PropSimulationStageTransition), MOJPROP_DB_ALIAS)
        self.assertTrue(
            router.allow_migrate(
                MOJPROP_DB_ALIAS,
                "prop_firm",
                "propsimulationstagetransition",
                model=PropSimulationStageTransition,
            )
        )

    def test_stage_transition_is_not_allowed_on_default_database(self):
        router = MojPropDatabaseRouter()
        self.assertFalse(
            router.allow_migrate(
                "default",
                "prop_firm",
                "propsimulationstagetransition",
                model=PropSimulationStageTransition,
            )
        )


    def test_wallet_nonce_is_read_write_and_migration_routed_to_isolated_alias(self):
        router = MojPropDatabaseRouter()
        self.assertEqual(router.db_for_read(PropSimulationWalletProofNonce), MOJPROP_DB_ALIAS)
        self.assertEqual(router.db_for_write(PropSimulationWalletProofNonce), MOJPROP_DB_ALIAS)
        self.assertTrue(
            router.allow_migrate(
                MOJPROP_DB_ALIAS,
                "prop_firm",
                "propsimulationwalletproofnonce",
                model=PropSimulationWalletProofNonce,
            )
        )

    def test_wallet_nonce_is_not_allowed_on_default_database(self):
        router = MojPropDatabaseRouter()
        self.assertFalse(
            router.allow_migrate(
                "default",
                "prop_firm",
                "propsimulationwalletproofnonce",
                model=PropSimulationWalletProofNonce,
            )
        )


class SimulationFeedCursorRouterTests(SimpleTestCase):
    def test_feed_cursor_is_read_write_and_migration_routed_to_isolated_alias(self):
        router = MojPropDatabaseRouter()
        self.assertEqual(router.db_for_read(PropSimulationFeedCursor), MOJPROP_DB_ALIAS)
        self.assertEqual(router.db_for_write(PropSimulationFeedCursor), MOJPROP_DB_ALIAS)
        self.assertTrue(
            router.allow_migrate(
                MOJPROP_DB_ALIAS,
                "prop_firm",
                "propsimulationfeedcursor",
                model=PropSimulationFeedCursor,
            )
        )

    def test_feed_cursor_is_not_allowed_on_default_database(self):
        router = MojPropDatabaseRouter()
        self.assertFalse(
            router.allow_migrate(
                "default",
                "prop_firm",
                "propsimulationfeedcursor",
                model=PropSimulationFeedCursor,
            )
        )


class SimulationFeedCursorValidationTests(SimpleTestCase):
    def make_cursor(self, **overrides):
        from uuid import uuid4
        values = {
            "account_id": uuid4(),
            "provider_id": "licensed-provider",
            "symbol": "EURUSD",
            "key_id": "provider-key-v1",
            "policy_version": "starter30-v1",
        }
        values.update(overrides)
        return PropSimulationFeedCursor(**values)

    def test_uninitialized_cursor_has_no_event_metadata(self):
        cursor = self.make_cursor()
        cursor.clean()
        self.assertEqual(cursor.last_provider_sequence, 0)

    def test_initialized_cursor_requires_digest_and_timestamps(self):
        from django.core.exceptions import ValidationError
        cursor = self.make_cursor(last_provider_sequence=1)
        with self.assertRaises(ValidationError):
            cursor.clean()

    def test_quarantined_cursor_requires_reason(self):
        from django.core.exceptions import ValidationError
        cursor = self.make_cursor(status=PropSimulationFeedCursor.Status.QUARANTINED)
        with self.assertRaises(ValidationError):
            cursor.clean()

    def test_active_cursor_rejects_quarantine_reason(self):
        from django.core.exceptions import ValidationError
        cursor = self.make_cursor(quarantine_reason="unexpected")
        with self.assertRaises(ValidationError):
            cursor.clean()
