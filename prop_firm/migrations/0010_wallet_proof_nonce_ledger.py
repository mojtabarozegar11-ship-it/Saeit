"""Add a durable one-time replay ledger for signed Starter30 wallet challenges."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("prop_firm", "0009_single_owner_receiver"),
    ]

    operations = [
        migrations.CreateModel(
            name="PropSimulationWalletNonce",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nonce_digest", models.CharField(max_length=64)),
                ("invoice_ref", models.CharField(max_length=96)),
                ("buyer_digest", models.CharField(max_length=64)),
                ("claimed_at", models.DateTimeField(auto_now_add=True)),
            ],
            options={
                "indexes": [
                    models.Index(fields=["invoice_ref", "-claimed_at"], name="mp_wallet_nonce_invoice"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("nonce_digest",), name="mp_wallet_nonce_hash_uniq"),
                ],
            },
        ),
    ]
