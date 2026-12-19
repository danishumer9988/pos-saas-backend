from __future__ import annotations

import uuid

from django.db import models


class Category(models.Model):
    STATION_CHOICES = [
        ("kitchen", "Kitchen"),
        ("direct", "Direct / Counter"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="categories")
    name = models.CharField(max_length=120)
    unit_options = models.JSONField(default=list, blank=True)
    display_order = models.IntegerField(default=0)
    color = models.CharField(max_length=16, blank=True)
    station = models.CharField(max_length=16, choices=STATION_CHOICES, default="kitchen")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("company", "name")]
        ordering = ["display_order", "name"]

    def __str__(self) -> str:
        return self.name


class Brand(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="brands")
    name = models.CharField(max_length=120)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [("company", "name")]
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Product(models.Model):
    STATUS_CHOICES = [("active", "Active"), ("inactive", "Inactive")]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="products")
    sku = models.CharField(max_length=64)
    name = models.CharField(max_length=200)
    barcode = models.CharField(max_length=64, blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    brand = models.ForeignKey(Brand, on_delete=models.PROTECT, null=True, blank=True, related_name="products")
    unit = models.CharField(max_length=16, default="Piece")
    cost_price = models.BigIntegerField(default=0)
    sale_price = models.BigIntegerField(default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    stock = models.IntegerField(default=0)
    reserved = models.IntegerField(default=0)
    reorder_level = models.IntegerField(default=0)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="active")
    image_url = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)

    is_ongoing = models.BooleanField(default=False)
    has_variants = models.BooleanField(default=False)
    variants = models.JSONField(default=list, blank=True)

    display_order = models.IntegerField(default=0)
    color = models.CharField(max_length=16, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("company", "sku")]
        ordering = ["display_order", "name"]

    def __str__(self) -> str:
        return f"{self.sku} {self.name}"


class Deal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="deals")
    name = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    price = models.BigIntegerField(default=0)
    image_url = models.CharField(max_length=500, blank=True)
    status = models.CharField(max_length=16, default="active")
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class DealComponent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    deal = models.ForeignKey(Deal, on_delete=models.CASCADE, related_name="components")
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    quantity = models.IntegerField(default=1)
    variant_label = models.CharField(max_length=64, blank=True)
    variant_sku = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["id"]