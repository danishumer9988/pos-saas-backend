from django.db import transaction
from django.db.models import F
from rest_framework import serializers
from .models import Brand, Category, Product

class CategorySerializer(serializers.ModelSerializer):
    display_order = serializers.IntegerField(min_value=0, required=False)
    overwrite_display_order = serializers.BooleanField(write_only=True, required=False, default=False)

    class Meta:
        model = Category
        fields = ["id", "name", "unit_options", "display_order", "color", "overwrite_display_order"]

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
            "categoryName", "categoryId", "category_id", "brandName", "brandId",
            "display_order", "color", "overwrite_display_order",
            "created_at", "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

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
from .models import Deal, DealComponent

class DealComponentSerializer(serializers.ModelSerializer):
    productId = serializers.UUIDField(source="product.id")
    productName = serializers.CharField(source="product.name", read_only=True)
    productPrice = serializers.IntegerField(source="product.sale_price", read_only=True)
    variantLabel = serializers.CharField(source="variant_label", required=False)

    class Meta:
        model = DealComponent
        fields = ["id", "productId", "productName", "productPrice", "quantity", "variantLabel"]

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

    def create(self, validated_data):
        components_data = validated_data.pop("components_data", [])
        validated_data["company"] = self.context["request"].user.company
        deal = Deal.objects.create(**validated_data)
        for comp in components_data:
            DealComponent.objects.create(
                deal=deal,
                product_id=comp.get("productId"),
                quantity=comp.get("quantity", 1),
                variant_label=comp.get("variantLabel", ""),
            )
        return deal

    def update(self, instance, validated_data):
        components_data = validated_data.pop("components_data", None)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        
        if components_data is not None:
            instance.components.all().delete()
            for comp in components_data:
                DealComponent.objects.create(
                    deal=instance,
                    product_id=comp.get("productId"),
                    quantity=comp.get("quantity", 1),
                    variant_label=comp.get("variantLabel", ""),
                )
        return instance