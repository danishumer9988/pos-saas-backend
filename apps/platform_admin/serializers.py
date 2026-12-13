from django.utils import timezone
from rest_framework import serializers
from apps.accounts.models import Company, User
from apps.ops.models import POSCounter, ShopLocation
from .models import PaymentRecord


class CompanySerializer(serializers.ModelSerializer):
    counters_count = serializers.IntegerField(read_only=True)
    shop_locations_count = serializers.IntegerField(read_only=True)
    users_count = serializers.IntegerField(read_only=True)
    owner_email = serializers.SerializerMethodField()

    class Meta:
        model = Company
        fields = ["id", "name", "slug", "created_at", "is_verified", "subscription_status", "pricing_model", "company_price", "counter_price", "subscription_starts_at", "subscription_ends_at", "counters_count", "shop_locations_count", "users_count", "owner_email"]
        read_only_fields = ["id", "slug", "created_at", "counters_count", "shop_locations_count", "users_count", "owner_email"]

    def get_owner_email(self, obj):
        owner = obj.users.filter(role="owner").order_by("created_at").first()
        return owner.email if owner else "—"

    def validate(self, attrs):
        verified = attrs.get("is_verified", getattr(self.instance, "is_verified", False))
        status_value = attrs.get("subscription_status", getattr(self.instance, "subscription_status", "pending"))
        if status_value == "active" and not verified:
            raise serializers.ValidationError({"is_verified": "Verify the company before activating its subscription."})
        return attrs

    def update(self, instance, validated_data):
        was_verified = instance.is_verified
        instance = super().update(instance, validated_data)
        if instance.is_verified and not was_verified and not instance.verified_at:
            instance.verified_at = timezone.now()
            instance.save(update_fields=["verified_at"])
        return instance


class PlatformUserSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company.name", read_only=True)

    class Meta:
        model = User
        fields = ["id", "full_name", "email", "phone", "role", "is_active", "is_staff", "is_superuser", "company_name", "created_at", "last_active_at"]
        read_only_fields = ["id", "full_name", "email", "phone", "is_staff", "is_superuser", "company_name", "created_at", "last_active_at"]

    def validate_role(self, value):
        allowed = {choice[0] for choice in User._meta.get_field("role").choices}
        if value not in allowed:
            raise serializers.ValidationError("Select a valid company role.")
        if self.instance and self.instance.is_superuser:
            raise serializers.ValidationError("Platform Super Admin roles cannot be changed here.")
        return value


class PaymentRecordSerializer(serializers.ModelSerializer):
    company_name = serializers.CharField(source="company.name", read_only=True)
    company_id = serializers.PrimaryKeyRelatedField(source="company", queryset=Company.objects.all(), write_only=True)

    class Meta:
        model = PaymentRecord
        fields = ["id", "company_id", "company_name", "amount", "currency", "status", "method", "reference", "due_date", "paid_at", "notes", "created_at"]
        read_only_fields = ["id", "paid_at", "created_at"]

    def create(self, validated_data):
        if validated_data.get("status") == "paid":
            validated_data["paid_at"] = timezone.now()
        return super().create(validated_data)

    def update(self, instance, validated_data):
        if validated_data.get("status") == "paid" and instance.status != "paid":
            validated_data["paid_at"] = timezone.now()
        return super().update(instance, validated_data)
