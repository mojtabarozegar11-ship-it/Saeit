"""MojProp signal commerce and delivery evidence."""
import uuid
from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q


class Migration(migrations.Migration):
    dependencies = [("mojprop_commerce", "0001_initial")]
    operations = [
        migrations.CreateModel(name="SignalPlan", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("code", models.CharField(max_length=48, unique=True)), ("title", models.CharField(max_length=160)),
            ("duration_days", models.PositiveSmallIntegerField()), ("price", models.DecimalField(decimal_places=6, max_digits=18)),
            ("currency", models.CharField(max_length=12)), ("terms_version", models.CharField(max_length=32)), ("active", models.BooleanField(default=False)),
        ]),
        migrations.CreateModel(name="SignalSubscription", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("status", models.CharField(choices=[("pending", "Pending"), ("active", "Active"), ("suspended", "Suspended"), ("expired", "Expired"), ("revoked", "Revoked")], default="pending", max_length=16)),
            ("starts_at", models.DateTimeField(blank=True, null=True)), ("ends_at", models.DateTimeField(blank=True, null=True)),
            ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="signal_subscriptions", to="mojprop_commerce.buyer")),
            ("order_line", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="signal_subscription", to="mojprop_commerce.orderline")),
            ("plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="subscriptions", to="mojprop_commerce.signalplan")),
        ]),
        migrations.CreateModel(name="ResearchIssue", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("issue_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("version", models.PositiveIntegerField()),
            ("headline", models.CharField(max_length=240)), ("payload", models.JSONField(default=dict)),
            ("source_digest", models.CharField(max_length=64)), ("source_rights_reference", models.CharField(max_length=240)),
            ("status", models.CharField(choices=[("draft", "Draft"), ("review", "Under review"), ("published", "Published"), ("withdrawn", "Withdrawn")], default="draft", max_length=16)),
            ("published_at", models.DateTimeField(blank=True, null=True)), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("plan", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="issues", to="mojprop_commerce.signalplan")),
        ]),
        migrations.CreateModel(name="SignalDeliveryReceipt", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("delivery_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
            ("idempotency_key", models.CharField(max_length=128, unique=True)), ("channel", models.CharField(max_length=32)),
            ("recipient_subject", models.UUIDField()), ("delivered_at", models.DateTimeField()), ("evidence_digest", models.CharField(max_length=64)),
            ("issue", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="delivery_receipts", to="mojprop_commerce.researchissue")),
            ("subscription", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="delivery_receipts", to="mojprop_commerce.signalsubscription")),
        ]),
        migrations.AddConstraint(model_name="signalplan", constraint=models.CheckConstraint(condition=Q(duration_days__gt=0), name="mpc_signal_days_pos")),
        migrations.AddConstraint(model_name="signalplan", constraint=models.CheckConstraint(condition=Q(price__gt=0), name="mpc_signal_price_pos")),
        migrations.AddConstraint(model_name="researchissue", constraint=models.UniqueConstraint(fields=("plan", "version"), name="mpc_issue_plan_version")),
        migrations.AddConstraint(model_name="signaldeliveryreceipt", constraint=models.UniqueConstraint(fields=("subscription", "issue"), name="mpc_delivery_once")),
    ]
