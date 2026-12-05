from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("mpw_commerce", "0007_signal_subscription_site_identity"),
    ]

    operations = [
        migrations.CreateModel(
            name="MojPropSignalDelivery",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True,
                                           serialize=False, verbose_name="ID")),
                ("site_key", models.CharField(db_index=True, default="mojprop", max_length=24)),
                ("retrieved_at", models.DateTimeField(blank=True, null=True)),
                ("acknowledged_at", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("buyer", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="mojprop_signal_deliveries",
                    to=settings.AUTH_USER_MODEL)),
                ("issue", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="mojprop_deliveries",
                    to="mpw_commerce.signalresearchissue")),
                ("subscription", models.ForeignKey(
                    on_delete=django.db.models.deletion.PROTECT,
                    related_name="mojprop_deliveries",
                    to="mpw_commerce.signalsubscription")),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("subscription", "issue"),
                                             name="mojprop_signal_delivery_once"),
                    models.CheckConstraint(condition=models.Q(site_key="mojprop"),
                                           name="mojprop_signal_delivery_tenant_only"),
                    models.CheckConstraint(
                        condition=models.Q(acknowledged_at__isnull=True)
                                  | models.Q(retrieved_at__isnull=False),
                        name="mojprop_signal_ack_requires_retrieval"),
                ],
                "indexes": [
                    models.Index(fields=["buyer", "site_key", "created_at"],
                                 name="mojprop_sig_deliv_buyer_idx"),
                ],
            },
        ),
    ]
