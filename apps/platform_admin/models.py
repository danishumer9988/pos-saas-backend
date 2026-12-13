import uuid
from django.conf import settings
from django.db import models


class PaymentRecord(models.Model):
    STATUS_CHOICES = [("pending", "Pending"), ("paid", "Paid"), ("overdue", "Overdue"), ("void", "Void")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="platform_payments")
    amount = models.PositiveBigIntegerField(help_text="Amount in the smallest currency unit, e.g. paisa.")
    currency = models.CharField(max_length=8, default="PKR")
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default="pending")
    method = models.CharField(max_length=32, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    due_date = models.DateField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.company.name} · {self.currency} {self.amount} · {self.status}"
