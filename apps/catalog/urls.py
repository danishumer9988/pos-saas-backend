from rest_framework.routers import DefaultRouter
from .views import BrandViewSet, CategoryViewSet, ProductByBarcodeView, ProductViewSet, DealViewSet

router = DefaultRouter()
router.register("products", ProductViewSet, basename="products")
router.register("categories", CategoryViewSet, basename="categories")
router.register("brands", BrandViewSet, basename="brands")
router.register("deals", DealViewSet, basename="deals")
router.register("products/by-barcode", ProductByBarcodeView, basename="product-by-barcode")

urlpatterns = router.urls