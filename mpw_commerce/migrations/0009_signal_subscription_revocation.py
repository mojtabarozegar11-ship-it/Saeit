from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("mpw_commerce", "0008_mojprop_signal_delivery"),
    ]

    operations = [
        migrations.CreateModel(
            name="SignalSubscriptionRevocation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("reason", models.TextField()),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("actor", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="signal_subscription_revocations",
                    to=settings.AUTH_USER_MODEL)),
                ("subscription", models.OneToOneField(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="revocation",
                    to="mpw_commerce.signalsubscription")),
            ],
            options={
                "indexes": [
                    models.Index(fields=["created_at"], name="signal_revoke_date_idx"),
                ],
            },
        ),
    ]
