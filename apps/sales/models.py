from __future__ import annotations
import uuid
from django.db import models

class Sale(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="sales")
    counter = models.ForeignKey("ops.POSCounter", on_delete=models.SET_NULL, null=True, blank=True, related_name="sales")
    order = models.ForeignKey("sales.Order", on_delete=models.SET_NULL, null=True, blank=True, related_name="sales")
    invoice_no = models.CharField(max_length=32)
    customer = models.ForeignKey("parties.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    customer_name = models.CharField(max_length=200, blank=True)
    customer_phone = models.CharField(max_length=32, blank=True)
    cashier = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True)
    cashier_name = models.CharField(max_length=200, blank=True)
    subtotal = models.BigIntegerField(default=0)
    discount = models.BigIntegerField(default=0)
    tax = models.BigIntegerField(default=0)
    total = models.BigIntegerField(default=0)
    paid = models.BigIntegerField(default=0)
    due = models.BigIntegerField(default=0)
    change = models.BigIntegerField(default=0)
    status = models.CharField(max_length=16, default="paid")
    order_type = models.CharField(max_length=20, default="dine_in")
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = [("company", "invoice_no")]
        ordering = ["-created_at"]

class SaleLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    deal = models.ForeignKey("catalog.Deal", on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64)
    unit_price = models.BigIntegerField()
    quantity = models.IntegerField()
    discount = models.BigIntegerField(default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.BigIntegerField(default=0)
    total = models.BigIntegerField()

class Payment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="payments")
    method = models.CharField(max_length=32)
    amount = models.BigIntegerField()
    received = models.BigIntegerField(null=True, blank=True)
    change = models.BigIntegerField(null=True, blank=True)

class SaleReturn(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="returns")
    return_no = models.CharField(max_length=32)
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="returns")
    customer_name = models.CharField(max_length=200, blank=True)
    refund_total = models.BigIntegerField(default=0)
    refund_method = models.CharField(max_length=32, default="cash")
    processed_by = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = [("company", "return_no")]
        ordering = ["-created_at"]

class ReturnLine(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sale_return = models.ForeignKey(SaleReturn, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64)
    purchased_qty = models.IntegerField()
    return_qty = models.IntegerField()
    unit_price = models.BigIntegerField()
    refund = models.BigIntegerField()
    reason = models.CharField(max_length=32)

class Order(models.Model):
    STATUS_CHOICES = [
        ('new', 'New'), ('preparing', 'Preparing'), ('ready', 'Ready'),
        ('served', 'Served'), ('completed', 'Completed'), ('cancelled', 'Cancelled'),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="orders")
    counter = models.ForeignKey("ops.POSCounter", on_delete=models.SET_NULL, null=True, blank=True, related_name="orders")
    order_no = models.CharField(max_length=32)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='new')
    order_type = models.CharField(max_length=20, default="dine_in")
    table_id = models.CharField(max_length=64, blank=True, null=True)
    table_name = models.CharField(max_length=64, blank=True)
    customer = models.ForeignKey("parties.Customer", on_delete=models.SET_NULL, null=True, blank=True)
    customer_name = models.CharField(max_length=200, blank=True)
    customer_phone = models.CharField(max_length=32, blank=True)
    subtotal = models.BigIntegerField(default=0)
    discount = models.BigIntegerField(default=0)
    tax = models.BigIntegerField(default=0)
    total = models.BigIntegerField(default=0)
    note = models.TextField(blank=True)
    stock_deducted = models.BooleanField(default=False)
    cancellation_reason = models.TextField(blank=True)
    cancelled_by = models.CharField(max_length=200, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    class Meta:
        unique_together = [("company", "order_no")]
        ordering = ["-created_at"]

class OrderItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    product = models.ForeignKey("catalog.Product", on_delete=models.SET_NULL, null=True, blank=True)
    deal = models.ForeignKey("catalog.Deal", on_delete=models.SET_NULL, null=True, blank=True)
    parent_item = models.ForeignKey("self", on_delete=models.CASCADE, null=True, blank=True, related_name="components")
    is_component = models.BooleanField(default=False)
    is_removed = models.BooleanField(default=False)
    removed_at = models.DateTimeField(null=True, blank=True)
    name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64)
    unit_price = models.BigIntegerField()
    quantity = models.IntegerField()
    discount = models.BigIntegerField(default=0)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.BigIntegerField(default=0)
    total = models.BigIntegerField()
    modifiers = models.JSONField(default=list, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

class OrderStatusHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="status_history")
    status = models.CharField(max_length=20)
    changed_by = models.CharField(max_length=200, blank=True)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]

class KitchenTicket(models.Model):
    TICKET_TYPES = [('initial', 'Initial'), ('addition', 'Addition'), ('modification', 'Modification'), ('cancellation', 'Cancellation')]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="kitchen_tickets")
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="kitchen_tickets")
    ticket_no = models.CharField(max_length=64)
    ticket_type = models.CharField(max_length=20, choices=TICKET_TYPES, default='initial')
    status = models.CharField(max_length=20, default='new')
    created_by = models.CharField(max_length=200, blank=True)
    note = models.TextField(blank=True)
    printed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        ordering = ["-created_at"]

class KitchenTicketItem(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey(KitchenTicket, on_delete=models.CASCADE, related_name="items")
    order_item = models.ForeignKey(OrderItem, on_delete=models.SET_NULL, null=True, blank=True)
    name = models.CharField(max_length=200)
    sku = models.CharField(max_length=64)
    quantity = models.IntegerField()
    modifiers = models.JSONField(default=list, blank=True)
    note = models.TextField(blank=True)