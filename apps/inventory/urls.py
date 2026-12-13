from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import StockMovementViewSet, StockAdjustmentView, StockCountViewSet
from apps.catalog.views import InventoryViewSet

router = DefaultRouter()
router.register("stock-movements", StockMovementViewSet, basename="stock-movements")
router.register("inventory", InventoryViewSet, basename="inventory")
router.register("inventory/counts", StockCountViewSet, basename="inventory-counts")

urlpatterns = [
    path("inventory/adjustments/", StockAdjustmentView.as_view()),
] + router.urls