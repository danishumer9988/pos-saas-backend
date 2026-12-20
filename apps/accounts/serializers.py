from __future__ import annotations

from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from .models import Company, User
from .permissions import permissions_for_company


class UserPublicSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="full_name")
    username = serializers.CharField(read_only=True)
    phone = serializers.CharField(required=False, allow_blank=True)
    permissions = serializers.SerializerMethodField()
    status = serializers.SerializerMethodField()
    lastActiveAt = serializers.DateTimeField(source="last_active_at", read_only=True, allow_null=True)
    joinedAt = serializers.DateTimeField(source="created_at", read_only=True)
    password = serializers.CharField(write_only=True, required=False, min_length=8)

    class Meta:
        model = User
        fields = ["id", "name", "username", "email", "phone", "role", "permissions", "status", "lastActiveAt", "joinedAt", "password"]
        read_only_fields = ["id", "username", "permissions", "status", "lastActiveAt", "joinedAt"]

    def get_status(self, obj: User):
        return "active" if obj.is_active else "inactive"

    def to_representation(self, instance):
        data = super().to_representation(instance)
        role_labels = {"owner": "Super Admin", "admin": "Admin", "inventory_manager": "Inventory Manager"}
        data["role"] = role_labels.get(instance.role, instance.role.title())
        return data

    def get_permissions(self, obj: User):
        return permissions_for_company(obj.company, obj.role)

    def validate_password(self, value):
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages)) from exc
        return value

    def validate_email(self, value):
        value = value.strip().lower()
        qs = User.objects.filter(email__iexact=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError("An employee with this email already exists.")
        return value

    def validate_role(self, value):
        normalized = value.strip().lower().replace(" ", "_")
        if normalized == "super_admin": normalized = "owner"
        allowed = {choice[0] for choice in User._meta.get_field("role").choices}
        if normalized not in allowed:
            raise serializers.ValidationError("Invalid employee role.")
        request = self.context.get("request")
        if request and request.user.role == "admin" and normalized in ("owner", "admin"):
            raise serializers.ValidationError("Admins cannot create owners or other admins.")
        return normalized

    def to_internal_value(self, data):
        incoming = data.copy()
        status_value = incoming.pop("status", None)
        result = super().to_internal_value(incoming)
        if status_value is not None:
            if status_value not in ("active", "inactive"):
                raise serializers.ValidationError({"status": "Status must be active or inactive."})
            result["is_active"] = status_value == "active"
        return result

    def create(self, validated_data):
        password = validated_data.pop("password", None)
        if not password:
            raise serializers.ValidationError({"password": "A password is required for a new employee."})
        user = User(**validated_data)
        user.set_password(password)
        user.save()
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop("password", None)
        for key, value in validated_data.items():
            setattr(instance, key, value)
        if password:
            instance.set_password(password)
        instance.save()
        return instance


class SignupSerializer(serializers.Serializer):
    company_name = serializers.CharField(max_length=200)
    full_name = serializers.CharField(max_length=200)
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, min_length=8)

    def validate_email(self, value: str) -> str:
        value = value.lower().strip()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError(
                "An account with this email already exists."
            )
        return value

    def validate_password(self, value: str) -> str:
        try:
            validate_password(value)
        except DjangoValidationError as exc:
            raise serializers.ValidationError(list(exc.messages)) from exc
        return value

    def create(self, validated_data):
        company = Company.create_with_unique_slug(validated_data["company_name"])
        user = User.objects.create_user(
            email=validated_data["email"],
            password=validated_data["password"],
            full_name=validated_data["full_name"],
            company=company,
            role="owner",
        )
        return user


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True)
    remember = serializers.BooleanField(default=False)

    def validate(self, attrs):
        email = attrs["email"].lower().strip()
        try:
            user = User.objects.get(email__iexact=email)
        except User.DoesNotExist as exc:
            raise serializers.ValidationError(
                {"detail": "Invalid email or password."}
            ) from exc
        if not user.check_password(attrs["password"]):
            raise serializers.ValidationError({"detail": "Invalid email or password."})
        if not user.is_active:
            raise serializers.ValidationError(
                {"detail": "This account has been deactivated."}
            )
        attrs["user"] = user
        return attrs


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True, min_length=8)
    confirm = serializers.CharField(write_only=True)

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm"]:
            raise serializers.ValidationError(
                {"field_errors": {"confirm": "Passwords must match."}}
            )
        try:
            validate_password(attrs["password"])
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"field_errors": {"password": list(exc.messages)}}) from exc
        return attrs