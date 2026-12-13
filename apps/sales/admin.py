from django.contrib import admin
from .models import Payment, Sale, SaleLine


class SaleLineInline(admin.TabularInline):
    model = SaleLine
    extra = 0


class PaymentInline(admin.TabularInline):
    model = Payment
    extra = 0


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("invoice_no", "company", "customer_name", "total", "status", "created_at")
    list_filter = ("status", "company")
    inlines = [SaleLineInline, PaymentInline]