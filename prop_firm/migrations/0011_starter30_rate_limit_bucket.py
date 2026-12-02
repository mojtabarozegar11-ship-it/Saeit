from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("prop_firm", "0010_starter30_wallet_proof_nonce"),
    ]

    operations = [
        migrations.CreateModel(
            name="PropSimulationRateLimitBucket",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("bucket_digest", models.CharField(max_length=64, unique=True)),
                ("scope", models.CharField(max_length=40)),
                ("window_started_at", models.DateTimeField()),
                ("attempts", models.PositiveIntegerField(default=0)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "indexes": [
                    models.Index(fields=["scope", "window_started_at"], name="mp_sim_rate_scope_window"),
                ],
                "constraints": [
                    models.CheckConstraint(condition=models.Q(attempts__gte=0), name="mp_sim_rate_attempts_nonnegative"),
                ],
            },
        ),
    ]