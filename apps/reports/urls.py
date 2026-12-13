from django.urls import path
from .views import (DashboardView, SalesReportView, InventoryReportView,
                    PurchasesReportView, ProfitReportView, TaxReportView,
                    AuditLogView, BackupView)

urlpatterns = [
    path("dashboard/", DashboardView.as_view()),
    path("sales/", SalesReportView.as_view()),
    path("inventory/", InventoryReportView.as_view()),
    path("purchases/", PurchasesReportView.as_view()),
    path("profit/", ProfitReportView.as_view()),
    path("tax/", TaxReportView.as_view()),
    path("audit-logs/", AuditLogView.as_view()),
    path("backup/", BackupView.as_view()),
]
