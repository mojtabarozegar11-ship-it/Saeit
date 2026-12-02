from unittest.mock import patch

from django.test import TransactionTestCase, override_settings

from prop_firm.models import PropSimulationRateLimitBucket
from prop_firm.starter30_rate_limit import (
    Starter30RateLimitExceeded,
    consume_rate_limit,
)


@override_settings(SECRET_KEY="test-only-secret-key-with-at-least-thirty-two-bytes")
class Starter30PersistentRateLimitTests(TransactionTestCase):
    # Exercise the limiter against Django's disposable default test database.
    # Production still routes the same model to the isolated MojProp DB alias.
    databases = {"default"}

    def setUp(self):
        # The full CI suite uses the ordinary default test DB. Production keeps
        # the isolated mojprop alias; only this unit test routes its model calls
        # to Django's disposable test database.
        patcher = patch("prop_firm.starter30_rate_limit.MOJPROP_DB_ALIAS", "default")
        patcher.start()
        self.addCleanup(patcher.stop)
        PropSimulationRateLimitBucket.objects.using("default").all().delete()

    def test_limit_is_shared_persisted_and_blocks_the_next_attempt(self):
        for _ in range(3):
            consume_rate_limit(
                scope="invoice-ip",
                subject="192.0.2.10",
                limit=3,
                window_seconds=900,
            )
        row = PropSimulationRateLimitBucket.objects.using("default").get()
        self.assertEqual(row.attempts, 3)
        with self.assertRaises(Starter30RateLimitExceeded):
            consume_rate_limit(
                scope="invoice-ip",
                subject="192.0.2.10",
                limit=3,
                window_seconds=900,
            )
        row.refresh_from_db(using="default")
        self.assertEqual(row.attempts, 3)

    def test_scopes_and_subjects_have_independent_budgets(self):
        consume_rate_limit(scope="invoice-ip", subject="192.0.2.10", limit=1, window_seconds=900)
        consume_rate_limit(scope="invoice-ip", subject="192.0.2.11", limit=1, window_seconds=900)
        consume_rate_limit(scope="invoice-email", subject="buyer@example.test", limit=1, window_seconds=900)
        self.assertEqual(
            PropSimulationRateLimitBucket.objects.using("default").count(), 3
        )

    def test_invalid_budget_is_rejected(self):
        with self.assertRaises(ValueError):
            consume_rate_limit(scope="invoice-ip", subject="192.0.2.10", limit=0, window_seconds=900)