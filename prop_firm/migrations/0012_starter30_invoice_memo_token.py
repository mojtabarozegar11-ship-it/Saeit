"""Persist unique invoice-bound Memo tokens; preserve legacy invoice rows."""
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("prop_firm", "0011_starter30_rate_limit_bucket"),
    ]

    operations = [
        migrations.AddField(
            model_name="propsimulationpayment",
            name="memo_token",
            field=models.CharField(blank=True, max_length=64, null=True, unique=True),
        ),
    ]
