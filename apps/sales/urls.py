from rest_framework.routers import DefaultRouter
from .views import SaleViewSet, ReturnViewSet, OrderViewSet, KitchenTicketViewSet

router = DefaultRouter()
router.register("sales", SaleViewSet, basename="sales")
router.register("returns", ReturnViewSet, basename="returns")
router.register("orders", OrderViewSet, basename="orders")
router.register("kitchen-tickets", KitchenTicketViewSet, basename="kitchen-tickets")

urlpatterns = router.urls