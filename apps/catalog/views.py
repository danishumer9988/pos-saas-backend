from apps.accounts.permissions import HasModulePermission
from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .models import Brand, Category, Product
from .serializers import BrandSerializer, CategorySerializer, ProductSerializer


class CategoryViewSet(viewsets.ModelViewSet):
    permission_module = "products"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = CategorySerializer
    pagination_class = None

    def get_queryset(self):
        return Category.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)


class BrandViewSet(viewsets.ModelViewSet):
    permission_module = "products"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = BrandSerializer
    pagination_class = None

    def get_queryset(self):
        return Brand.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)


class ProductViewSet(viewsets.ModelViewSet):
    permission_module = "products"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = ProductSerializer

    def get_queryset(self):
        qs = Product.objects.filter(company=self.request.user.company).select_related("category", "brand")
        
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(name__icontains=search) | qs.filter(sku__icontains=search) | qs.filter(barcode__icontains=search)
            
        category = self.request.query_params.get("categoryId")
        if category:
            qs = qs.filter(category_id=category)
            
        status_filter = self.request.query_params.get("status")
        if status_filter and status_filter != "all":
            qs = qs.filter(status=status_filter)
            
        # NEW: Filter by isOngoing
        is_ongoing = self.request.query_params.get("isOngoing")
        if is_ongoing == "false":
            qs = qs.filter(is_ongoing=False)
        elif is_ongoing == "true":
            qs = qs.filter(is_ongoing=True)

        return qs


class InventoryViewSet(ProductViewSet):
    """
    Same as ProductViewSet but strictly filters out ongoing items
    so they don't show up in Inventory or Stock tracking.
    """
    def get_queryset(self):
        qs = super().get_queryset()
        return qs.filter(is_ongoing=False)


class ProductByBarcodeView(viewsets.ViewSet):
    permission_module = "products"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def list(self, request):
        code = request.query_params.get("code", "").strip()
        if not code:
            return Response(None)
        try:
            product = Product.objects.get(company=request.user.company, barcode=code, status="active")
        except Product.DoesNotExist:
            try:
                product = Product.objects.get(company=request.user.company, sku=code, status="active")
            except Product.DoesNotExist:
                return Response(None)
        return Response({"product": ProductSerializer(product).data})
from .models import Deal
from .serializers import DealSerializer

class DealViewSet(viewsets.ModelViewSet):
    permission_module = "products"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = DealSerializer
    pagination_class = None

    def get_queryset(self):
        return Deal.objects.filter(company=self.request.user.company).prefetch_related("components__product")

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)