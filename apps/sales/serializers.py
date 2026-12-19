from rest_framework import serializers
from .models import (
    Payment, Sale, SaleLine, SaleReturn, ReturnLine,
    Order, OrderItem, OrderStatusHistory, KitchenTicket, KitchenTicketItem,
)


class PaymentSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payment
        fields = ["id", "method", "amount", "received", "change"]


class SaleLineSerializer(serializers.ModelSerializer):
    productId = serializers.UUIDField(source="product.id", allow_null=True, required=False)
    unitPrice = serializers.IntegerField(source="unit_price")
    taxRate = serializers.DecimalField(source="tax_rate", max_digits=5, decimal_places=2)
    taxAmount = serializers.IntegerField(source="tax_amount")

    class Meta:
        model = SaleLine
        fields = ["id", "productId", "name", "sku", "unitPrice", "quantity", "discount", "taxRate", "taxAmount", "total"]


class SaleSerializer(serializers.ModelSerializer):
    lines = SaleLineSerializer(many=True, read_only=True)
    payments = PaymentSerializer(many=True, read_only=True)
    invoiceNo = serializers.CharField(source="invoice_no")
    customerId = serializers.UUIDField(source="customer.id", allow_null=True)
    customerName = serializers.CharField(source="customer_name")
    customerPhone = serializers.CharField(source="customer_phone")
    cashierName = serializers.CharField(source="cashier_name")
    orderType = serializers.CharField(source="order_type")
    createdAt = serializers.DateTimeField(source="created_at")
    orderId = serializers.UUIDField(source="order.id", allow_null=True, read_only=True)

    class Meta:
        model = Sale
        fields = [
            "id", "invoiceNo", "customerId", "customerName", "customerPhone",
            "cashierName", "subtotal", "discount", "tax", "total", "paid", "due",
            "change", "status", "orderType", "note", "createdAt", "orderId", "lines", "payments",
        ]


class ReturnLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReturnLine
        fields = "__all__"


class SaleReturnSerializer(serializers.ModelSerializer):
    lines = ReturnLineSerializer(many=True, read_only=True)
    returnNo = serializers.CharField(source="return_no")
    createdAt = serializers.DateTimeField(source="created_at")

    class Meta:
        model = SaleReturn
        fields = "__all__"


class OrderItemSerializer(serializers.ModelSerializer):
    dealComponents = serializers.SerializerMethodField()

    def get_dealComponents(self, obj):
        if not obj.deal_id or obj.is_component:
            return []
        result = []
        for component in obj.components.filter(is_component=True, is_removed=False):
            variant_label = ""
            if component.product_id and component.product.has_variants:
                variant = next((item for item in (component.product.variants or []) if item.get("sku") == component.sku), None)
                variant_label = str((variant or {}).get("label") or "")
            result.append({
                "productId": str(component.product_id) if component.product_id else None,
                "name": component.product.name if component.product_id else component.name,
                "sku": component.sku,
                "quantity": component.quantity,
                "variantLabel": variant_label,
            })
        return result

    productId = serializers.UUIDField(source="product.id", allow_null=True, required=False)
    dealId = serializers.UUIDField(source="deal.id", allow_null=True, required=False)
    parentId = serializers.UUIDField(source="parent_item.id", allow_null=True, required=False)
    isComponent = serializers.BooleanField(source="is_component")
    isRemoved = serializers.BooleanField(source="is_removed")
    sendToKitchen = serializers.BooleanField(source="send_to_kitchen", read_only=True)
    unitPrice = serializers.IntegerField(source="unit_price")
    taxRate = serializers.DecimalField(source="tax_rate", max_digits=5, decimal_places=2)
    taxAmount = serializers.IntegerField(source="tax_amount")

    class Meta:
        model = OrderItem
        fields = [
            "id", "productId", "dealId", "parentId", "isComponent", "isRemoved",
            "sendToKitchen", "name", "sku", "unitPrice", "quantity", "discount",
            "taxRate", "taxAmount", "total", "modifiers", "note", "dealComponents",
        ]


class OrderSerializer(serializers.ModelSerializer):
    items = OrderItemSerializer(many=True, read_only=True)
    orderNo = serializers.CharField(source="order_no")
    orderType = serializers.CharField(source="order_type")
    customerId = serializers.UUIDField(source="customer.id", allow_null=True, required=False)
    customerName = serializers.CharField(source="customer_name", required=False)
    customerPhone = serializers.CharField(source="customer_phone", required=False)
    tableId = serializers.CharField(source="table_id", required=False, allow_null=True)
    tableName = serializers.CharField(source="table_name", required=False)
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    updatedAt = serializers.DateTimeField(source="updated_at", read_only=True)
    stockDeducted = serializers.BooleanField(source="stock_deducted")
    cancellationReason = serializers.CharField(source="cancellation_reason", required=False)
    cancelledBy = serializers.CharField(source="cancelled_by", required=False)
    cancelledAt = serializers.DateTimeField(source="cancelled_at", required=False)

    class Meta:
        model = Order
        fields = [
            "id", "orderNo", "status", "orderType", "tableId", "tableName",
            "customerId", "customerName", "customerPhone", "subtotal", "discount",
            "tax", "total", "note", "stockDeducted", "createdAt", "updatedAt",
            "items", "cancellationReason", "cancelledBy", "cancelledAt",
        ]


class KitchenTicketItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = KitchenTicketItem
        fields = ["id", "name", "sku", "quantity", "modifiers", "note"]


class KitchenTicketSerializer(serializers.ModelSerializer):
    items = KitchenTicketItemSerializer(many=True, read_only=True)
    ticketNo = serializers.CharField(source="ticket_no")
    ticketType = serializers.CharField(source="ticket_type")
    orderNo = serializers.CharField(source="order.order_no", read_only=True)
    tableName = serializers.CharField(source="order.table_name", read_only=True)
    orderType = serializers.CharField(source="order.order_type", read_only=True)
    createdAt = serializers.DateTimeField(source="created_at")

    class Meta:
        model = KitchenTicket
        fields = [
            "id", "ticketNo", "ticketType", "status", "orderNo", "tableName",
            "orderType", "createdBy", "note", "printedAt", "createdAt", "items",
        ]