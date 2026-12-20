import uuid

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import HasModulePermission
from apps.catalog.models import Product
from .models import StockMovement, StockCount
from .serializers import StockMovementSerializer, StockCountSerializer


class StockMovementViewSet(viewsets.ModelViewSet):
    permission_module = "inventory"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = StockMovementSerializer
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        qs = (
            StockMovement.objects.filter(company=self.request.user.company)
            .select_related("product")
            .order_by("-created_at")
        )
        product_id = self.request.query_params.get("productId")
        type_param = self.request.query_params.get("type")
        search = self.request.query_params.get("search", "").strip()
        if product_id:
            qs = qs.filter(product_id=product_id)
        if type_param and type_param != "all":
            qs = qs.filter(type=type_param)
        if search:
            qs = qs.filter(
                Q(product__name__icontains=search)
                | Q(product__sku__icontains=search)
                | Q(reference__icontains=search)
            )
        return qs


class StockAdjustmentView(APIView):
    permission_module = "inventory"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def post(self, request):
        data = request.data
        product_id = data.get("productId")
        variant_sku = str(data.get("variantSku") or "").strip()
        direction = data.get("direction", "decrease")
        quantity = int(data.get("quantity") or 0)
        reason = data.get("reason", "correction")
        note = data.get("note", "")

        if not product_id:
            return Response({"detail": "Product is required."}, status=400)
        if quantity <= 0:
            return Response({"detail": "Quantity must be greater than zero."}, status=400)

        with transaction.atomic():
            try:
                product = Product.objects.select_for_update().get(
                    id=product_id, company=request.user.company
                )
            except Product.DoesNotExist:
                return Response({"detail": "Product not found."}, status=404)

            if product.is_ongoing:
                return Response(
                    {"detail": "This product is ongoing (no stock tracking) and cannot be adjusted."},
                    status=400,
                )

            delta = quantity if direction == "increase" else -quantity
            movement_note = note or ""

            variants = list(product.variants or [])
            is_variant_product = bool(product.has_variants and variants)

            if is_variant_product:
                if not variant_sku:
                    return Response(
                        {"detail": "This product has variants. Select a variant to adjust."},
                        status=400,
                    )
                variant = next((v for v in variants if v.get("sku") == variant_sku), None)
                if variant is None:
                    return Response({"detail": "Variant not found."}, status=404)

                new_variant_stock = int(variant.get("stock", 0)) + delta
                if new_variant_stock < 0:
                    return Response(
                        {"detail": "Adjustment would take variant stock below zero."},
                        status=400,
                    )
                variant["stock"] = new_variant_stock
                product.variants = variants
                product.stock = sum(int(v.get("stock", 0)) for v in variants)
                movement_note = (
                    (movement_note + f" [variant {variant.get('label') or variant_sku}]").strip()
                )
            else:
                if variant_sku:
                    return Response(
                        {"detail": "This product does not have variants."},
                        status=400,
                    )
                if product.stock + delta < 0:
                    return Response(
                        {"detail": "Adjustment would take stock below zero."},
                        status=400,
                    )
                product.stock += delta

            product.save(update_fields=["stock", "variants", "updated_at"])

            ref = f"ADJ-{timezone.now():%Y%m%d}-{uuid.uuid4().hex[:4].upper()}"
            movement = StockMovement.objects.create(
                company=request.user.company,
                product=product,
                type="adjustment",
                quantity=delta,
                balance_after=product.stock,
                reference=ref,
                reason=reason,
                note=movement_note,
                user_name=request.user.full_name,
            )
            return Response(StockMovementSerializer(movement).data)


class StockCountViewSet(viewsets.ModelViewSet):
    permission_module = "inventory"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = StockCountSerializer
    pagination_class = None
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        return StockCount.objects.filter(company=self.request.user.company).order_by(
            "-created_at"
        )

    def create(self, request, *args, **kwargs):
        lines = request.data.get("lines") or []
        if not isinstance(lines, list) or not lines:
            return Response(
                {"detail": "Add at least one product to count."}, status=400
            )

        with transaction.atomic():
            product_ids = [
                line.get("productId")
                for line in lines
                if isinstance(line, dict) and line.get("productId")
            ]
            products = {
                str(p.id): p
                for p in Product.objects.select_for_update().filter(
                    company=request.user.company, id__in=product_ids
                )
            }

            ref = f"CNT-{timezone.now():%Y%m%d}-{uuid.uuid4().hex[:4].upper()}"
            items_counted = 0
            variances = 0

            for line in lines:
                pid = line.get("productId")
                counted_raw = line.get("countedQuantity")
                if not pid or counted_raw is None or counted_raw == "":
                    continue
                product = products.get(str(pid))
                if not product:
                    continue
                try:
                    counted = int(counted_raw)
                except (TypeError, ValueError):
                    continue
                if counted < 0:
                    continue

                items_counted += 1
                diff = counted - int(product.stock or 0)
                if diff != 0:
                    variances += 1
                    product.stock = counted
                    product.save(update_fields=["stock"])
                    StockMovement.objects.create(
                        company=request.user.company,
                        product=product,
                        type="adjustment",
                        quantity=diff,
                        balance_after=product.stock,
                        reference=ref,
                        reason="stock_count",
                        note=f"Stock count {ref}",
                        user_name=request.user.full_name,
                    )

            if items_counted == 0:
                return Response(
                    {"detail": "Enter counted quantities for at least one product."},
                    status=400,
                )

            count = StockCount.objects.create(
                company=request.user.company,
                reference=ref,
                items_counted=items_counted,
                variances=variances,
                status="completed",
                counted_by=request.user.full_name,
            )
            return Response(StockCountSerializer(count).data, status=201)