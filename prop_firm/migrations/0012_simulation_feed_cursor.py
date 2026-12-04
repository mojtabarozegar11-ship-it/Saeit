from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        ("prop_firm", "0011_starter30_rate_limit_bucket"),
    ]

    operations = [
        migrations.CreateModel(
            name="PropSimulationFeedCursor",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("provider_id", models.CharField(max_length=64)),
                ("symbol", models.CharField(max_length=32)),
                ("key_id", models.CharField(max_length=96)),
                ("last_provider_sequence", models.PositiveBigIntegerField(default=0)),
                ("last_event_digest", models.CharField(blank=True, max_length=64)),
                ("last_quote_at", models.DateTimeField(blank=True, null=True)),
                ("last_ingested_at", models.DateTimeField(blank=True, null=True)),
                ("policy_version", models.CharField(max_length=32)),
                ("status", models.CharField(choices=[("active", "Active"), ("quarantined", "Quarantined"), ("revoked", "Provider key revoked")], default="active", max_length=16)),
                ("quarantine_reason", models.CharField(blank=True, max_length=160)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("account", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="feed_cursors", to="prop_firm.propsimulationaccount")),
            ],
            options={
                "indexes": [
                    models.Index(fields=["account", "status"], name="mp_sim_feed_cursor_status"),
                    models.Index(fields=["provider_id", "symbol", "status"], name="mp_sim_feed_cursor_provider"),
                ],
                "constraints": [
                    models.UniqueConstraint(fields=("account", "provider_id", "symbol"), name="mp_sim_feed_cursor_scope"),
                    models.CheckConstraint(condition=models.Q(("last_provider_sequence__gte", 0)), name="mp_sim_feed_cursor_seq_nonnegative"),
                ],
            },
        ),
    ]
