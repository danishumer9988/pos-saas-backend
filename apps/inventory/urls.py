from django.urls import path
from rest_framework.routers import DefaultRouter
from .views import StockMovementViewSet, StockAdjustmentView, StockCountViewSet
from apps.catalog.views import InventoryViewSet

router = DefaultRouter()
router.register("stock-movements", StockMovementViewSet, basename="stock-movements")
# IMPORTANT: register "inventory/counts" BEFORE "inventory" so it is not
# swallowed by InventoryViewSet detail route (inventory/<pk>/).
router.register("inventory/counts", StockCountViewSet, basename="inventory-counts")
router.register("inventory", InventoryViewSet, basename="inventory")

urlpatterns = [
    path("inventory/adjustments/", StockAdjustmentView.as_view()),
] + router.urls