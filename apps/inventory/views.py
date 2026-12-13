from apps.accounts.permissions import HasModulePermission
from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db import transaction

from apps.catalog.models import Product
from .models import StockMovement, StockCount
from .serializers import StockMovementSerializer, StockCountSerializer


class StockMovementViewSet(viewsets.ModelViewSet):
    permission_module = "inventory"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = StockMovementSerializer

    def get_queryset(self):
        qs = StockMovement.objects.filter(company=self.request.user.company).select_related("product").order_by("-created_at")
        product_id = self.request.query_params.get("productId")
        type_param = self.request.query_params.get("type")
        search = self.request.query_params.get("search", "").strip()
        if product_id:
            qs = qs.filter(product_id=product_id)
        if type_param and type_param != "all":
            qs = qs.filter(type=type_param)
        if search:
            qs = qs.filter(product__name__icontains=search) | qs.filter(product__sku__icontains=search) | qs.filter(reference__icontains=search)
        return qs


class StockAdjustmentView(APIView):
    permission_module = "inventory"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def post(self, request):
        data = request.data
        product_id = data.get("productId")
        direction = data.get("direction", "decrease")
        quantity = int(data.get("quantity") or 0)
        reason = data.get("reason", "correction")
        note = data.get("note", "")

        if quantity <= 0:
            return Response({"detail": "Quantity must be greater than zero."}, status=400)

        with transaction.atomic():
            try:
                product = Product.objects.select_for_update().get(id=product_id, company=request.user.company)
            except Product.DoesNotExist:
                return Response({"detail": "Product not found."}, status=404)

            delta = quantity if direction == "increase" else -quantity
            if product.stock + delta < 0:
                return Response({"detail": "Adjustment would take stock below zero."}, status=400)

            product.stock += delta
            product.save(update_fields=["stock"])

            movement = StockMovement.objects.create(
                company=request.user.company,
                product=product,
                type="adjustment",
                quantity=delta,
                balance_after=product.stock,
                reference=f"ADJ-{int(product.id.hex[:6], 16)}",
                reason=reason,
                note=note,
                user_name=request.user.full_name,
            )
            return Response(StockMovementSerializer(movement).data)


class StockCountViewSet(viewsets.ModelViewSet):
    permission_module = "inventory"
    http_method_names = ["get", "head", "options"]  # Writes require line-level stock reconciliation.
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = StockCountSerializer

    def get_queryset(self):
        qs = StockCount.objects.filter(company=self.request.user.company).order_by("-created_at")
        return qs

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)