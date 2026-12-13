from django.contrib import admin
from .models import PaymentRecord


@admin.register(PaymentRecord)
class PaymentRecordAdmin(admin.ModelAdmin):
    list_display = ("company", "amount", "currency", "status", "method", "due_date", "created_at")
    list_filter = ("status", "currency", "method")
    search_fields = ("company__name", "reference")
    readonly_fields = ("id", "created_at", "paid_at")
