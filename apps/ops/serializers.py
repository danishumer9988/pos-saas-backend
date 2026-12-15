from rest_framework import serializers
from django.utils import timezone
from .models import (
    Floor, Table, Notification, Expense, Purchase, RegisterSession,
    Reservation, WaitingListEntry,
)


class FloorSerializer(serializers.ModelSerializer):
    class Meta:
        model = Floor
        fields = ["id", "name"]
        read_only_fields = ["id"]


class TableSerializer(serializers.ModelSerializer):
    class Meta:
        model = Table
        fields = ["id", "name", "capacity", "status", "floor", "x", "y"]
        read_only_fields = ["id"]
        extra_kwargs = {
            'floor': {'required': False, 'allow_null': True}
        }


class NotificationSerializer(serializers.ModelSerializer):
    createdAt = serializers.DateTimeField(source="created_at")

    class Meta:
        model = Notification
        fields = ["id", "type", "title", "body", "read", "createdAt"]


class ExpenseSerializer(serializers.ModelSerializer):
    reference = serializers.CharField(read_only=True)
    paymentMethod = serializers.CharField(source="payment_method", required=False, allow_blank=True)
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    employeeName = serializers.CharField(source="employee_name", required=False, allow_blank=True)

    class Meta:
        model = Expense
        fields = ["id", "reference", "category", "amount", "date", "paymentMethod", "description", "employeeName", "createdAt"]
        read_only_fields = ["id", "reference", "createdAt"]

    def validate(self, attrs):
        if attrs.get("amount", 0) <= 0:
            raise serializers.ValidationError({"amount": "Amount must be greater than zero."})
        return attrs

    def create(self, validated_data):
        import uuid
        validated_data["company"] = self.context["request"].user.company
        validated_data["reference"] = f"EXP-{timezone.now():%y%m%d}-{uuid.uuid4().hex[:6].upper()}"
        return Expense.objects.create(**validated_data)


class PurchaseSerializer(serializers.ModelSerializer):
    purchaseNo = serializers.CharField(source="purchase_no", read_only=True)
    supplierId = serializers.UUIDField(source="supplier_id", required=False, allow_null=True)
    supplierName = serializers.CharField(source="supplier_name", required=False, allow_blank=True)
    supplierInvoiceNo = serializers.CharField(source="supplier_invoice_no", required=False, allow_blank=True)
    paymentMethod = serializers.CharField(source="payment_method", required=False, allow_blank=True)
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    subtotal = serializers.SerializerMethodField()
    discount = serializers.SerializerMethodField()
    tax = serializers.SerializerMethodField()

    class Meta:
        model = Purchase
        fields = ["id", "purchaseNo", "supplierId", "supplierName", "supplierInvoiceNo", "lines", "subtotal", "discount", "tax", "total", "paid", "due", "status", "paymentMethod", "date", "createdAt"]
        read_only_fields = ["id", "purchaseNo", "createdAt", "subtotal", "discount", "tax", "due", "status"]

    def get_subtotal(self, obj):
        return sum(float(x.get("cost", 0)) * float(x.get("quantity", 0)) for x in obj.lines)

    def get_discount(self, obj):
        return sum(float(x.get("discount", 0)) for x in obj.lines)

    def get_tax(self, obj):
        return sum(max(0, float(x.get("cost", 0)) * float(x.get("quantity", 0)) - float(x.get("discount", 0))) * float(x.get("taxRate", 0)) / 100 for x in obj.lines)

    def validate(self, attrs):
        company = self.context["request"].user.company
        supplier_id = attrs.get("supplier_id")
        if supplier_id:
            from apps.parties.models import Supplier
            if not Supplier.objects.filter(id=supplier_id, company=company).exists():
                raise serializers.ValidationError({"supplierId": "Supplier does not belong to this company."})
        lines = attrs.get("lines", [])
        if not isinstance(lines, list) or not lines:
            raise serializers.ValidationError({"lines": "Add at least one purchase line."})
        from apps.catalog.models import Product
        product_ids = [line.get("productId") for line in lines if isinstance(line, dict)]
        if len(product_ids) != len(lines) or any(not product_id for product_id in product_ids):
            raise serializers.ValidationError({"lines": "Every purchase line must include a product."})
        products = {str(x.id): x for x in Product.objects.filter(company=company, id__in=product_ids)}
        if len(products) != len(set(product_ids)):
            raise serializers.ValidationError({"lines": "One or more products are invalid for this company."})
        calculated = 0
        normalized_lines = []
        for line in lines:
            try:
                product = products[str(line["productId"])]
                raw_qty = float(line.get("quantity", 0))
                qty = int(raw_qty)
                cost = int(round(float(line.get("cost", product.cost_price))))
                discount = int(round(float(line.get("discount", 0))))
                if qty <= 0 or raw_qty != qty or cost < 0 or discount < 0 or discount > qty * cost:
                    raise ValueError()
                net = qty * cost - discount
                tax_rate = float(product.tax_rate)
                tax = int(round(net * tax_rate / 100))
                line_total = net + tax
                calculated += line_total
                normalized_lines.append({
                    "productId": str(product.id), "name": product.name, "sku": product.sku,
                    "quantity": qty, "cost": cost, "discount": discount,
                    "taxRate": tax_rate, "total": line_total,
                })
            except (KeyError, TypeError, ValueError):
                raise serializers.ValidationError({"lines": "Purchase line quantity, cost or discount is invalid."})
        attrs["lines"] = normalized_lines
        attrs["_validated_products"] = products
        attrs["_calculated_total"] = calculated
        return attrs

    def create(self, validated_data):
        products = validated_data.pop("_validated_products")
        total = validated_data.pop("_calculated_total")
        company = self.context["request"].user.company
        paid = int(validated_data.get("paid", 0))
        if paid < 0 or paid > total:
            raise serializers.ValidationError({"paid": "Paid amount must be between zero and the purchase total."})
        import uuid
        validated_data["purchase_no"] = f"PUR-{timezone.now():%y%m%d}-{uuid.uuid4().hex[:6].upper()}"
        validated_data["company"] = company
        validated_data["total"] = total
        validated_data["due"] = total - paid
        purchase = Purchase.objects.create(**validated_data)
        from apps.inventory.models import StockMovement
        from apps.catalog.models import Product
        for line in purchase.lines:
            product = Product.objects.select_for_update().get(id=line["productId"], company=company)
            qty = int(line["quantity"])
            if product.has_variants and product.variants:
                variants = list(product.variants)
                variants[0]["stock"] = int(variants[0].get("stock", 0)) + qty
                product.variants = variants
                product.stock = sum(int(v.get("stock", 0)) for v in variants)
            else:
                product.stock += qty
            product.save(update_fields=["stock", "variants", "updated_at"])
            StockMovement.objects.create(
                company=company, product=product, type="purchase", quantity=qty,
                balance_after=product.stock, reference=purchase.purchase_no,
                reason="purchase", note="Goods received through purchase",
                user_name=self.context["request"].user.full_name,
            )
        return purchase


class RegisterSessionSerializer(serializers.ModelSerializer):
    counterId = serializers.UUIDField(source="counter_id", required=False, allow_null=True)
    cashierId = serializers.UUIDField(source="cashier_id", required=False, allow_null=True)
    cashSales = serializers.IntegerField(source="cash_sales", read_only=True)
    cardSales = serializers.IntegerField(source="card_sales", read_only=True)
    cashRefunds = serializers.IntegerField(source="cash_refunds", read_only=True)
    registerName = serializers.CharField(source="register_name")
    cashierName = serializers.CharField(source="cashier_name", required=False)
    openingCash = serializers.IntegerField(source="opening_cash")
    countedCash = serializers.IntegerField(source="counted_cash", required=False, allow_null=True)
    openedAt = serializers.DateTimeField(source="opened_at", read_only=True)
    closedAt = serializers.DateTimeField(source="closed_at", read_only=True)

    class Meta:
        model = RegisterSession
        fields = ["id", "registerName", "counterId", "cashierId", "cashierName", "openingCash", "cashSales", "cardSales", "cashRefunds", "expenses", "countedCash", "status", "openedAt", "closedAt", "note"]
        read_only_fields = ["id", "cashSales", "cardSales", "cashRefunds", "expenses", "status", "openedAt", "closedAt"]


class ReservationSerializer(serializers.ModelSerializer):
    customerName = serializers.CharField(source="customer_name")
    customerPhone = serializers.CharField(source="customer_phone", required=False, allow_blank=True)
    partySize = serializers.IntegerField(source="party_size", min_value=1)
    durationMinutes = serializers.IntegerField(source="duration_minutes", required=False, min_value=15)
    tableId = serializers.UUIDField(source="table_id", required=False, allow_null=True)
    tableName = serializers.SerializerMethodField()
    specialRequests = serializers.CharField(source="special_requests", required=False, allow_blank=True)
    createdBy = serializers.CharField(source="created_by", read_only=True)
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    updatedAt = serializers.DateTimeField(source="updated_at", read_only=True)

    class Meta:
        model = Reservation
        fields = [
            "id", "customerName", "customerPhone", "partySize",
            "date", "time", "durationMinutes", "tableId", "tableName",
            "status", "specialRequests", "createdBy", "createdAt", "updatedAt",
        ]
        read_only_fields = ["id", "tableName", "createdBy", "createdAt", "updatedAt"]

    def get_tableName(self, obj):
        return obj.table.name if obj.table else ""

    def validate_tableId(self, value):
        if value is None:
            return value
        company = self.context["request"].user.company
        if not Table.objects.filter(id=value, company=company).exists():
            raise serializers.ValidationError("Table does not belong to this company.")
        return value


class WaitingListEntrySerializer(serializers.ModelSerializer):
    customerName = serializers.CharField(source="customer_name")
    customerPhone = serializers.CharField(source="customer_phone", required=False, allow_blank=True)
    partySize = serializers.IntegerField(source="party_size", min_value=1)
    quotedWaitMinutes = serializers.IntegerField(source="quoted_wait_minutes", required=False, min_value=0)
    tableId = serializers.UUIDField(source="table_id", required=False, allow_null=True)
    tableName = serializers.SerializerMethodField()
    calledAt = serializers.DateTimeField(source="called_at", read_only=True, allow_null=True)
    seatedAt = serializers.DateTimeField(source="seated_at", read_only=True, allow_null=True)
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    updatedAt = serializers.DateTimeField(source="updated_at", read_only=True)

    class Meta:
        model = WaitingListEntry
        fields = [
            "id", "customerName", "customerPhone", "partySize",
            "quotedWaitMinutes", "status", "tableId", "tableName",
            "notes", "calledAt", "seatedAt", "createdAt", "updatedAt",
        ]
        read_only_fields = ["id", "tableName", "calledAt", "seatedAt", "createdAt", "updatedAt"]

    def get_tableName(self, obj):
        return obj.table.name if obj.table else ""

    def validate_tableId(self, value):
        if value is None:
            return value
        company = self.context["request"].user.company
        if not Table.objects.filter(id=value, company=company).exists():
            raise serializers.ValidationError("Table does not belong to this company.")
        return value