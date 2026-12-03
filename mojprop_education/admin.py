from django.contrib import admin
from django.contrib.admin import ModelAdmin
from .models import EducationPrivateAsset, EducationPrivateAssetAccess


@admin.register(EducationPrivateAsset)
class EducationPrivateAssetAdmin(ModelAdmin):
    list_display = ("id", "resource", "site_key", "file_name", "file_size", "active", "approved")
    list_filter = ("site_key", "active", "approved")
    search_fields = ("file_name", "storage_key", "resource__title")
    readonly_fields = ("created_at", "updated_at")

    def has_add_permission(self, request):
        return request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser


@admin.register(EducationPrivateAssetAccess)
class EducationPrivateAssetAccessAdmin(ModelAdmin):
    list_display = ("asset", "user", "created_at")
    list_filter = ("created_at",)
    search_fields = ("user__username", "asset__file_name")
    readonly_fields = ("asset", "user", "created_at", "updated_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return request.user.is_superuser
