from rest_framework import serializers
from .models import StockMovement, StockCount


class StockMovementSerializer(serializers.ModelSerializer):
    productId = serializers.UUIDField(source="product.id")
    productName = serializers.CharField(source="product.name")
    sku = serializers.CharField(source="product.sku")
    balanceAfter = serializers.IntegerField(source="balance_after")
    userName = serializers.CharField(source="user_name")
    createdAt = serializers.DateTimeField(source="created_at")

    class Meta:
        model = StockMovement
        fields = [
            "id", "productId", "productName", "sku", "type", "quantity",
            "balanceAfter", "reference", "reason", "note",
            "userName", "createdAt",
        ]


class StockCountSerializer(serializers.ModelSerializer):
    itemsCounted = serializers.IntegerField(source="items_counted")
    countedBy = serializers.CharField(source="counted_by")
    createdAt = serializers.DateTimeField(source="created_at")

    class Meta:
        model = StockCount
        fields = [
            "id", "reference", "itemsCounted",
            "variances", "status", "countedBy", "createdAt",
        ]