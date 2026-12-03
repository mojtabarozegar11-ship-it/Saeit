from django.conf import settings
from django.db import models
from core.models import EducationResource


class TimestampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class EducationPrivateAsset(TimestampedModel):
    """Private downloadable file bound to one approved education resource."""
    resource = models.ForeignKey(
        EducationResource, on_delete=models.PROTECT, related_name="private_assets"
    )
    site_key = models.CharField(max_length=32, default="mojprop")
    storage_key = models.CharField(max_length=500)
    file_name = models.CharField(max_length=255)
    content_type = models.CharField(max_length=150, default="application/octet-stream")
    file_size = models.PositiveBigIntegerField()
    sha256 = models.CharField(max_length=64)
    active = models.BooleanField(default=False)
    approved = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=("site_key", "storage_key"),
                name="uniq_edu_private_asset_tenant_key",
            ),
        ]
        indexes = [models.Index(fields=("site_key", "active", "approved"))]


class EducationPrivateAssetAccess(TimestampedModel):
    """Successful private asset download audit without collecting IP addresses."""
    asset = models.ForeignKey(
        EducationPrivateAsset, on_delete=models.PROTECT, related_name="access_events"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="education_asset_accesses"
    )

    class Meta:
        indexes = [models.Index(fields=("asset", "created_at"))]


