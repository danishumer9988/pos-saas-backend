from __future__ import annotations

import uuid

from django.db import models


class StockMovement(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE)
    product = models.ForeignKey("catalog.Product", on_delete=models.CASCADE)
    type = models.CharField(max_length=32)
    quantity = models.IntegerField()
    balance_after = models.IntegerField()
    reference = models.CharField(max_length=64, blank=True)
    reason = models.CharField(max_length=32, blank=True)
    note = models.TextField(blank=True)
    user_name = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class StockCount(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE)
    reference = models.CharField(max_length=64)
    items_counted = models.IntegerField(default=0)
    variances = models.IntegerField(default=0)
    status = models.CharField(max_length=32, default="in_progress")
    counted_by = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)