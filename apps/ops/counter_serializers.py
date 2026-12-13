from rest_framework import serializers
from .models import ShopLocation, POSCounter, POSDevice, CashierAssignment

class ShopLocationSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShopLocation
        fields = ["id", "name", "code", "address", "phone", "is_default", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]

class POSCounterSerializer(serializers.ModelSerializer):
    location_name = serializers.CharField(source="location.name", read_only=True)
    default_cashier_id = serializers.SerializerMethodField()
    default_cashier_name = serializers.SerializerMethodField()
    devices_count = serializers.IntegerField(source="devices.count", read_only=True)

    class Meta:
        model = POSCounter
        fields = ["id", "location", "location_name", "name", "code", "status", "allow_temporary_cashiers", "default_cashier_id", "default_cashier_name", "devices_count", "created_at"]
        read_only_fields = ["id", "created_at", "default_cashier_id", "default_cashier_name", "devices_count"]

    def get_default_cashier_id(self, obj):
        assignment = obj.cashier_assignments.filter(assignment_type="default", is_active=True).select_related("cashier").first()
        return str(assignment.cashier_id) if assignment else None

    def get_default_cashier_name(self, obj):
        assignment = obj.cashier_assignments.filter(assignment_type="default", is_active=True).select_related("cashier").first()
        return assignment.cashier.full_name if assignment else None

class CashierAssignmentSerializer(serializers.ModelSerializer):
    cashier_name = serializers.CharField(source="cashier.full_name", read_only=True)
    counter_name = serializers.CharField(source="counter.name", read_only=True)
    class Meta:
        model = CashierAssignment
        fields = ["id", "cashier", "cashier_name", "counter", "counter_name", "assignment_type", "starts_at", "ends_at", "is_active", "created_at"]
        read_only_fields = ["id", "created_at"]
