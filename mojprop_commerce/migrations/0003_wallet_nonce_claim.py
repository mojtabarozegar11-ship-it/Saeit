"""Durable one-time wallet proof claims bound to MojProp invoices."""
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("mojprop_commerce", "0002_signal_commerce"),
    ]

    operations = [
        migrations.CreateModel(
            name="WalletNonceClaim",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("nonce_digest", models.CharField(max_length=64, unique=True)),
                ("claimed_at", models.DateTimeField()),
                ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="wallet_nonce_claims", to="mojprop_commerce.buyer")),
                ("challenge", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="nonce_claim", to="mojprop_commerce.walletchallenge")),
                ("invoice", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="wallet_nonce_claim", to="mojprop_commerce.invoice")),
            ],
        ),
    ]
