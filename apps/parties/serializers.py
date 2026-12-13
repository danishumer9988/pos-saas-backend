from rest_framework import serializers
from .models import Customer, Supplier


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = [
            "id", "code", "name", "phone", "email", "address",
            "credit_limit", "outstanding", "total_purchases",
            "purchase_count", "last_purchase_at", "status", "created_at",
        ]
        read_only_fields = ["id", "code", "outstanding", "total_purchases",
                            "purchase_count", "last_purchase_at", "created_at"]


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = [
            "id", "name", "company_name", "phone", "email", "address",
            "tax_number", "opening_balance", "outstanding", "total_purchases",
            "status", "created_at",
        ]
        read_only_fields = ["id", "created_at"]