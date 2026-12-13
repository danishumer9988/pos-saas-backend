"""Explicit unavailable endpoints. Do not return fake success or empty business data."""
from django.urls import path
from apps.core.views import NotImplementedView

stub_urlpatterns = [
    path("audit-logs/", NotImplementedView.as_view()),
    path("reports/sales/", NotImplementedView.as_view()),
    path("reports/inventory/", NotImplementedView.as_view()),
    path("reports/purchases/", NotImplementedView.as_view()),
    path("reports/profit/", NotImplementedView.as_view()),
    path("reports/tax/", NotImplementedView.as_view()),
    path("backup/", NotImplementedView.as_view()),
]
