from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import PlatformOverviewView, CompanyViewSet, PlatformUserViewSet, PaymentRecordViewSet

router = DefaultRouter()
router.register("companies", CompanyViewSet, basename="platform-companies")
router.register("users", PlatformUserViewSet, basename="platform-users")
router.register("payments", PaymentRecordViewSet, basename="platform-payments")

urlpatterns = [path("overview/", PlatformOverviewView.as_view(), name="platform-overview")] + router.urls
