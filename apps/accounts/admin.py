from django.contrib import admin
from django.utils import timezone
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Company, User
from apps.ops.models import ShopLocation, POSCounter



@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_verified", "subscription_status", "pricing_model", "company_price", "counter_price", "created_at")
    list_filter = ("is_verified", "subscription_status", "pricing_model")
    search_fields = ("name", "slug", "users__email")
    fieldsets = (
        ("Company", {"fields": ("name", "slug")}),
        ("Customer verification", {"fields": ("is_verified", "verified_at", "subscription_status")}),
        ("Admin-managed pricing", {"fields": ("pricing_model", "company_price", "counter_price", "subscription_starts_at", "subscription_ends_at")}),
        ("Timestamps", {"fields": ("created_at", "updated_at")}),
    )
    readonly_fields = ("created_at", "updated_at")

    def has_module_permission(self, request):
        return bool(request.user.is_superuser)

    def has_view_permission(self, request, obj=None):
        return bool(request.user.is_superuser)

    def has_add_permission(self, request):
        return bool(request.user.is_superuser)

    def has_change_permission(self, request, obj=None):
        return bool(request.user.is_superuser)

    def has_delete_permission(self, request, obj=None):
        return bool(request.user.is_superuser)

    def save_model(self, request, obj, form, change):
        if obj.is_verified and obj.verified_at is None:
            obj.verified_at = timezone.now()
        elif not obj.is_verified:
            obj.verified_at = None
        super().save_model(request, obj, form, change)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    ordering = ("email",)
    list_display = ("email", "full_name", "company", "role", "is_active")
    list_filter = ("role", "is_active", "company")
    search_fields = ("email", "full_name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Profile", {"fields": ("full_name", "company", "role")}),
        ("Permissions", {"fields": ("is_active", "is_staff", "is_superuser")}),
    )
    add_fieldsets = ((None, {"classes": ("wide",), "fields": ("email", "full_name", "company", "role", "password1", "password2")}),)
