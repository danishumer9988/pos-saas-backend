from django.contrib import admin
from .models import CompanySettings, Expense, Purchase, RegisterSession, Table

admin.site.register(CompanySettings)
admin.site.register(Expense)
admin.site.register(RegisterSession)
admin.site.register(Purchase)
admin.site.register(Table)

from .models import ShopLocation, POSCounter, POSDevice, CashierAssignment
admin.site.register(ShopLocation)
admin.site.register(POSCounter)
admin.site.register(POSDevice)
admin.site.register(CashierAssignment)

from .models import AuditEvent, BackupSnapshot

@admin.register(AuditEvent)
class AuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "company", "actor", "action", "entity_type", "entity_id")
    list_filter = ("action", "created_at")
    search_fields = ("company__name", "actor__email", "summary", "entity_id")
    readonly_fields = tuple(field.name for field in AuditEvent._meta.fields)
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False

@admin.register(BackupSnapshot)
class BackupSnapshotAdmin(admin.ModelAdmin):
    list_display = ("created_at", "company", "created_by", "label")
    readonly_fields = tuple(field.name for field in BackupSnapshot._meta.fields)
    def has_add_permission(self, request): return False
    def has_change_permission(self, request, obj=None): return False

from .models import RegisterCashMovement, RegisterHandover
admin.site.register(RegisterCashMovement)
admin.site.register(RegisterHandover)
