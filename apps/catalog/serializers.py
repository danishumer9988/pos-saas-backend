from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import F
from rest_framework import serializers
from .models import Brand, Category, Product, Deal, DealComponent


class CategorySerializer(serializers.ModelSerializer):
    display_order = serializers.IntegerField(min_value=0, required=False)
    overwrite_display_order = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Category
        fields = ["id", "name", "unit_options", "display_order", "color", "station", "overwrite_display_order"]

    @transaction.atomic
    def create(self, validated_data):
        overwrite = validated_data.pop("overwrite_display_order", False)
        company = self.context["request"].user.company
        position = max(0, int(validated_data.get("display_order", 0)))
        if overwrite:
            Category.objects.filter(company=company, display_order__gte=position).update(display_order=F("display_order") + 1)
        validated_data["company"] = company
        return Category.objects.create(**validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        overwrite = validated_data.pop("overwrite_display_order", False)
        old_position = instance.display_order
        new_position = max(0, int(validated_data.get("display_order", old_position)))
        if overwrite and new_position != old_position:
            Category.objects.filter(company=instance.company, display_order__gt=old_position).update(display_order=F("display_order") - 1)
            Category.objects.filter(company=instance.company, display_order__gte=new_position).exclude(pk=instance.pk).update(display_order=F("display_order") + 1)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        return instance


class BrandSerializer(serializers.ModelSerializer):
    class Meta:
        model = Brand
        fields = ["id", "name"]


class ProductSerializer(serializers.ModelSerializer):
    categoryName = serializers.CharField(source="category.name", read_only=True)
    categoryId = serializers.UUIDField(write_only=True, required=False)
    category_id = serializers.UUIDField(source="category.id", read_only=True)
    station = serializers.CharField(source="category.station", read_only=True)

    brandName = serializers.CharField(source="brand.name", read_only=True, default="")
    brandId = serializers.UUIDField(write_only=True, required=False, allow_null=True)
    display_order = serializers.IntegerField(min_value=0, required=False)
    overwrite_display_order = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Product
        fields = [
            "id", "sku", "name", "barcode", "unit",
            "cost_price", "sale_price", "tax_rate",
            "stock", "reserved", "reorder_level", "status",
            "image_url", "description", "is_ongoing", "has_variants", "variants",
            "categoryName", "categoryId", "category_id", "station",
            "brandName", "brandId",
            "display_order", "color", "overwrite_display_order",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at", "station"]

    @transaction.atomic
    def create(self, validated_data):
        category_id = validated_data.pop("categoryId", None)
        brand_id = validated_data.pop("brandId", None)
        overwrite = validated_data.pop("overwrite_display_order", False)
        if not category_id:
            raise serializers.ValidationError({"categoryId": "Category is required."})
        company = self.context["request"].user.company
        category = Category.objects.get(id=category_id, company=company)
        position = max(0, int(validated_data.get("display_order", 0)))
        if overwrite:
            Product.objects.filter(company=company, category=category, display_order__gte=position).update(display_order=F("display_order") + 1)
        validated_data["category"] = category
        if brand_id:
            validated_data["brand"] = Brand.objects.get(id=brand_id, company=company)
        validated_data["company"] = company
        return super().create(validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        category_id = validated_data.pop("categoryId", None)
        brand_id = validated_data.pop("brandId", None)
        overwrite = validated_data.pop("overwrite_display_order", False)
        old_category = instance.category
        old_position = instance.display_order
        new_category = Category.objects.get(id=category_id, company=instance.company) if category_id else old_category
        new_position = max(0, int(validated_data.get("display_order", old_position)))
        category_changed = new_category.id != old_category.id
        if category_changed:
            Product.objects.filter(company=instance.company, category=old_category, display_order__gt=old_position).update(display_order=F("display_order") - 1)
            if overwrite:
                Product.objects.filter(company=instance.company, category=new_category, display_order__gte=new_position).exclude(pk=instance.pk).update(display_order=F("display_order") + 1)
        elif overwrite and new_position != old_position:
            Product.objects.filter(company=instance.company, category=old_category, display_order__gt=old_position).update(display_order=F("display_order") - 1)
            Product.objects.filter(company=instance.company, category=new_category, display_order__gte=new_position).exclude(pk=instance.pk).update(display_order=F("display_order") + 1)
        if category_id:
            validated_data["category"] = new_category
        if brand_id is not None:
            if brand_id == "":
                validated_data["brand"] = None
            else:
                validated_data["brand"] = Brand.objects.get(id=brand_id, company=instance.company)
        return super().update(instance, validated_data)


class DealComponentSerializer(serializers.ModelSerializer):
    productId = serializers.UUIDField(source="product.id", read_only=True)
    productName = serializers.CharField(source="product.name", read_only=True)
    productPrice = serializers.IntegerField(source="product.sale_price", read_only=True)
    variantSku = serializers.CharField(source="variant_sku", read_only=True)
    variantLabel = serializers.CharField(source="variant_label", read_only=True)

    class Meta:
        model = DealComponent
        fields = ["id", "productId", "productName", "productPrice", "quantity", "variantSku", "variantLabel"]


class DealSerializer(serializers.ModelSerializer):
    components = DealComponentSerializer(many=True, read_only=True)
    components_data = serializers.ListField(write_only=True, required=False)
    startDate = serializers.DateField(source="start_date", required=False, allow_null=True)
    endDate = serializers.DateField(source="end_date", required=False, allow_null=True)
    imageUrl = serializers.CharField(source="image_url", required=False)

    class Meta:
        model = Deal
        fields = [
            "id", "name", "description", "price", "imageUrl", "status",
            "startDate", "endDate", "created_at", "components", "components_data",
        ]

    def _validated_components(self, components_data, company):
        validated = []
        for index, component in enumerate(components_data):
            product_id = component.get("productId") or component.get("product_id")
            try:
                product_id = serializers.UUIDField().run_validation(product_id)
                product = Product.objects.get(id=product_id, company=company)
            except (Product.DoesNotExist, DjangoValidationError, serializers.ValidationError, ValueError, TypeError):
                raise serializers.ValidationError({"components_data": {index: "Select a valid product belonging to this company."}})

            try:
                quantity = int(component.get("quantity", 1))
            except (TypeError, ValueError):
                quantity = 0
            if quantity < 1:
                raise serializers.ValidationError({"components_data": {index: "Quantity must be at least 1."}})

            variant_sku = str(component.get("variantSku") or component.get("variant_sku") or "").strip()
            variant_label = ""
            if product.has_variants:
                selected_variant = next((variant for variant in (product.variants or []) if variant.get("sku") == variant_sku), None)
                if selected_variant is None:
                    raise serializers.ValidationError({"components_data": {index: f"Select a valid measurement for {product.name}."}})
                variant_label = str(selected_variant.get("label") or "")
            elif variant_sku:
                raise serializers.ValidationError({"components_data": {index: f"{product.name} does not have measurements."}})

            validated.append({"product": product, "quantity": quantity, "variant_sku": variant_sku, "variant_label": variant_label})
        if not validated:
            raise serializers.ValidationError({"components_data": "Add at least one deal component."})
        return validated

    @transaction.atomic
    def create(self, validated_data):
        components_data = validated_data.pop("components_data", [])
        # Defensive: perform_create may pass company=... which lands inside
        # validated_data. Remove it so the kwargs below do not collide.
        validated_data.pop("company", None)
        company = self.context["request"].user.company
        components = self._validated_components(components_data, company)
        deal = Deal.objects.create(company=company, **validated_data)
        for component in components:
            DealComponent.objects.create(deal=deal, **component)
        return deal

    @transaction.atomic
    def update(self, instance, validated_data):
        components_data = validated_data.pop("components_data", None)
        validated_data.pop("company", None)
        components = None
        if components_data is not None:
            components = self._validated_components(components_data, instance.company)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        if components is not None:
            instance.components.all().delete()
            for component in components:
                DealComponent.objects.create(deal=instance, **component)
        return instance