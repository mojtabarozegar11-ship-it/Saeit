"""Initial independent MojProp commerce schema; routed only to the mojprop alias."""
import uuid
from django.db import migrations, models
import django.db.models.deletion
from django.db.models import Q


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [
        migrations.CreateModel(name="Buyer", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("subject_id", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
            ("email_digest", models.CharField(blank=True, db_index=True, max_length=64)),
            ("status", models.CharField(choices=[("pending", "Pending"), ("active", "Active"), ("blocked", "Blocked")], default="pending", max_length=16)),
            ("contact_snapshot", models.JSONField(blank=True, default=dict)),
        ]),
        migrations.CreateModel(name="CatalogProduct", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("sku", models.CharField(max_length=64, unique=True)), ("title", models.CharField(max_length=240)),
            ("product_type", models.CharField(choices=[("prop", "Prop challenge"), ("signal", "Research signals"), ("education", "Education"), ("report", "Report"), ("service", "Service")], max_length=32)),
            ("price", models.DecimalField(decimal_places=6, max_digits=18)), ("currency", models.CharField(default="TRX", max_length=12)),
            ("terms_version", models.CharField(max_length=32)), ("terms_snapshot", models.JSONField(default=dict)), ("active", models.BooleanField(default=False)),
        ]),
        migrations.CreateModel(name="Lead", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("lead_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("request_type", models.CharField(max_length=32)),
            ("request_snapshot", models.JSONField(default=dict)), ("status", models.CharField(choices=[("received", "Received"), ("review", "Under review"), ("quoted", "Quoted"), ("closed", "Closed")], default="received", max_length=20)),
            ("buyer", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="leads", to="mojprop_commerce.buyer")),
        ]),
        migrations.CreateModel(name="Quote", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("quote_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("amount", models.DecimalField(decimal_places=6, max_digits=18)),
            ("currency", models.CharField(max_length=12)), ("terms_version", models.CharField(max_length=32)), ("terms_snapshot", models.JSONField(default=dict)),
            ("expires_at", models.DateTimeField()), ("accepted_at", models.DateTimeField(blank=True, null=True)),
            ("lead", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="quotes", to="mojprop_commerce.lead")),
        ]),
        migrations.CreateModel(name="Order", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("order_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("idempotency_key", models.UUIDField(unique=True)),
            ("status", models.CharField(choices=[("draft", "Draft"), ("awaiting_payment", "Awaiting payment"), ("paid", "Paid"), ("cancelled", "Cancelled"), ("review", "Manual review")], default="draft", max_length=20)),
            ("currency", models.CharField(max_length=12)), ("total", models.DecimalField(decimal_places=6, max_digits=18)),
            ("terms_snapshot", models.JSONField(default=dict)), ("placed_at", models.DateTimeField(blank=True, null=True)),
            ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="orders", to="mojprop_commerce.buyer")),
        ]),
        migrations.CreateModel(name="OrderLine", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("quantity", models.PositiveIntegerField(default=1)), ("unit_price", models.DecimalField(decimal_places=6, max_digits=18)), ("product_snapshot", models.JSONField(default=dict)),
            ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="lines", to="mojprop_commerce.order")),
            ("product", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="order_lines", to="mojprop_commerce.catalogproduct")),
        ]),
        migrations.CreateModel(name="Invoice", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("invoice_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("network", models.CharField(max_length=32)),
            ("asset", models.CharField(max_length=12)), ("recipient", models.CharField(max_length=100)), ("expected_sender", models.CharField(max_length=100)), ("wallet_challenge_ref", models.UUIDField()), ("amount_atomic", models.CharField(max_length=80)),
            ("expires_at", models.DateTimeField()), ("status", models.CharField(choices=[("awaiting", "Awaiting finality"), ("paid", "Finalized payment"), ("expired", "Expired"), ("review", "Manual review")], default="awaiting", max_length=16)),
            ("order", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="invoice", to="mojprop_commerce.order")),
        ]),
        migrations.CreateModel(name="ChainReceipt", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("network", models.CharField(max_length=32)), ("txid", models.CharField(max_length=80)), ("sender", models.CharField(max_length=100)),
            ("recipient", models.CharField(max_length=100)), ("amount_atomic", models.CharField(max_length=80)), ("block_number", models.PositiveBigIntegerField()),
            ("evidence_digest", models.CharField(max_length=64)), ("verifier", models.CharField(max_length=64)), ("finalized_at", models.DateTimeField()),
            ("invoice", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="receipt", to="mojprop_commerce.invoice")),
        ]),
        migrations.CreateModel(name="LedgerEntry", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("entry_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("idempotency_key", models.CharField(max_length=128, unique=True)),
            ("entry_type", models.CharField(choices=[("credit", "Credit"), ("debit", "Debit"), ("reversal", "Reversal"), ("adjustment", "Adjustment")], max_length=16)),
            ("amount", models.DecimalField(decimal_places=6, max_digits=18)), ("currency", models.CharField(max_length=12)),
            ("source_ref", models.CharField(max_length=128)), ("metadata", models.JSONField(default=dict)), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="ledger_entries", to="mojprop_commerce.buyer")),
            ("order", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT, related_name="ledger_entries", to="mojprop_commerce.order")),
        ], options={"ordering": ["created_at", "id"]}),
        migrations.CreateModel(name="WalletChallenge", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("challenge_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("network", models.CharField(max_length=32)),
            ("address", models.CharField(max_length=100)), ("nonce_digest", models.CharField(max_length=64, unique=True)), ("message_digest", models.CharField(max_length=64)),
            ("expires_at", models.DateTimeField()), ("verified_at", models.DateTimeField(blank=True, null=True)), ("consumed_at", models.DateTimeField(blank=True, null=True)),
            ("failed_attempts", models.PositiveSmallIntegerField(default=0)), ("created_at", models.DateTimeField(auto_now_add=True)),
            ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="wallet_challenges", to="mojprop_commerce.buyer")),
        ]),
        migrations.CreateModel(name="Entitlement", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("created_at", models.DateTimeField(auto_now_add=True)), ("updated_at", models.DateTimeField(auto_now=True)),
            ("entitlement_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)),
            ("kind", models.CharField(choices=[("simulation", "Simulation"), ("signals", "Signals"), ("education", "Education"), ("report", "Report"), ("service", "Service")], max_length=24)),
            ("status", models.CharField(choices=[("pending", "Pending"), ("active", "Active"), ("suspended", "Suspended"), ("expired", "Expired"), ("revoked", "Revoked")], default="pending", max_length=16)),
            ("starts_at", models.DateTimeField(blank=True, null=True)), ("ends_at", models.DateTimeField(blank=True, null=True)), ("delivery_snapshot", models.JSONField(default=dict)),
            ("buyer", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="entitlements", to="mojprop_commerce.buyer")),
            ("order_line", models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name="entitlement", to="mojprop_commerce.orderline")),
        ]),
        migrations.CreateModel(name="OutboxEvent", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("event_ref", models.UUIDField(default=uuid.uuid4, editable=False, unique=True)), ("aggregate_type", models.CharField(max_length=64)),
            ("aggregate_ref", models.CharField(max_length=128)), ("event_type", models.CharField(max_length=64)), ("idempotency_key", models.CharField(max_length=128, unique=True)),
            ("payload", models.JSONField(default=dict)), ("available_at", models.DateTimeField()), ("processed_at", models.DateTimeField(blank=True, null=True)),
            ("attempts", models.PositiveIntegerField(default=0)), ("last_error_code", models.CharField(blank=True, max_length=64)), ("created_at", models.DateTimeField(auto_now_add=True)),
        ]),
        migrations.CreateModel(name="InboxEvent", fields=[
            ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
            ("provider", models.CharField(max_length=64)), ("external_event_id", models.CharField(max_length=160)), ("payload_digest", models.CharField(max_length=64)),
            ("received_at", models.DateTimeField(auto_now_add=True)), ("processed_at", models.DateTimeField(blank=True, null=True)), ("outcome", models.CharField(default="received", max_length=24)),
        ]),
        migrations.AddConstraint(model_name="catalogproduct", constraint=models.CheckConstraint(condition=Q(price__gt=0), name="mpc_product_price_pos")),
        migrations.AddConstraint(model_name="quote", constraint=models.CheckConstraint(condition=Q(amount__gt=0), name="mpc_quote_amount_pos")),
        migrations.AddConstraint(model_name="order", constraint=models.CheckConstraint(condition=Q(total__gt=0), name="mpc_order_total_pos")),
        migrations.AddConstraint(model_name="orderline", constraint=models.CheckConstraint(condition=Q(quantity__gt=0), name="mpc_line_qty_pos")),
        migrations.AddConstraint(model_name="orderline", constraint=models.CheckConstraint(condition=Q(unit_price__gt=0), name="mpc_line_price_pos")),
        migrations.AddConstraint(model_name="ledgerentry", constraint=models.CheckConstraint(condition=Q(amount__gt=0), name="mpc_ledger_amount_pos")),
        migrations.AddConstraint(model_name="chainreceipt", constraint=models.UniqueConstraint(fields=("network", "txid"), name="mpc_receipt_network_tx")),
        migrations.AddConstraint(model_name="inboxevent", constraint=models.UniqueConstraint(fields=("provider", "external_event_id"), name="mpc_inbox_provider_event")),
        migrations.AddIndex(model_name="outboxevent", index=models.Index(fields=["processed_at", "available_at"], name="mpc_outbox_pending")),
    ]
