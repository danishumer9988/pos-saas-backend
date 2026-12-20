from __future__ import annotations

import uuid

from django.db import models
from django.utils import timezone


class Floor(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="floors")
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Table(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="tables")
    name = models.CharField(max_length=50)
    capacity = models.IntegerField(default=2)
    floor = models.ForeignKey(Floor, on_delete=models.SET_NULL, null=True, blank=True, related_name="tables")
    status = models.CharField(max_length=20, default="free")
    x = models.FloatField(default=20)
    y = models.FloatField(default=20)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class CompanySettings(models.Model):
    company = models.OneToOneField("accounts.Company", on_delete=models.CASCADE, related_name="settings")
    data = models.JSONField(default=dict)


class Expense(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE)
    reference = models.CharField(max_length=32)
    category = models.CharField(max_length=32)
    amount = models.BigIntegerField()
    date = models.DateField()
    payment_method = models.CharField(max_length=32, blank=True)
    description = models.TextField(blank=True)
    employee_name = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class RegisterSession(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE)
    register_name = models.CharField(max_length=64)
    cashier_name = models.CharField(max_length=200)
    counter = models.ForeignKey("ops.POSCounter", on_delete=models.SET_NULL, null=True, blank=True, related_name="register_sessions")
    cashier = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="register_sessions")
    opening_cash = models.BigIntegerField(default=0)
    cash_sales = models.BigIntegerField(default=0)
    card_sales = models.BigIntegerField(default=0)
    cash_refunds = models.BigIntegerField(default=0)
    expenses = models.BigIntegerField(default=0)
    counted_cash = models.BigIntegerField(null=True, blank=True)
    status = models.CharField(max_length=16, default="open")
    opened_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True)


class Purchase(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE)
    purchase_no = models.CharField(max_length=32)
    supplier = models.ForeignKey("parties.Supplier", on_delete=models.SET_NULL, null=True)
    supplier_name = models.CharField(max_length=200, blank=True)
    total = models.BigIntegerField(default=0)
    paid = models.BigIntegerField(default=0)
    due = models.BigIntegerField(default=0)
    status = models.CharField(max_length=16, default="received")
    supplier_invoice_no = models.CharField(max_length=64, blank=True)
    payment_method = models.CharField(max_length=32, blank=True)
    date = models.DateField(null=True, blank=True)
    lines = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Notification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE)
    type = models.CharField(max_length=32)
    title = models.CharField(max_length=200)
    body = models.TextField(blank=True)
    read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return self.title


class ShopLocation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="shop_locations")
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=32, blank=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=32, blank=True)
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["company", "code"], condition=~models.Q(code=""), name="uniq_shop_location_code")]

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.is_default:
            ShopLocation.objects.filter(company=self.company).exclude(pk=self.pk).update(is_default=False)

    def __str__(self):
        return self.name


class POSCounter(models.Model):
    STATUS_CHOICES = [("active", "Active"), ("inactive", "Inactive")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="pos_counters")
    location = models.ForeignKey(ShopLocation, on_delete=models.CASCADE, related_name="counters")
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=32)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="active")
    allow_temporary_cashiers = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["location", "code"], name="uniq_counter_code_per_location")]

    def __str__(self):
        return f"{self.location.name} / {self.name}"


class POSDevice(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="pos_devices")
    counter = models.ForeignKey(POSCounter, on_delete=models.CASCADE, related_name="devices")
    label = models.CharField(max_length=120)
    secret_hash = models.CharField(max_length=128, unique=True)
    is_active = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class CashierAssignment(models.Model):
    ASSIGNMENT_TYPES = [("default", "Default"), ("temporary", "Temporary")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="cashier_assignments")
    cashier = models.ForeignKey("accounts.User", on_delete=models.CASCADE, related_name="counter_assignments")
    counter = models.ForeignKey(POSCounter, on_delete=models.CASCADE, related_name="cashier_assignments")
    assignment_type = models.CharField(max_length=16, choices=ASSIGNMENT_TYPES, default="default")
    starts_at = models.DateTimeField(default=timezone.now)
    ends_at = models.DateTimeField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    assigned_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, related_name="created_counter_assignments")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["company", "cashier", "is_active"])]


class AuditEvent(models.Model):
    """Immutable, tenant-scoped business audit trail."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="audit_events")
    actor = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_events")
    action = models.CharField(max_length=80)
    entity_type = models.CharField(max_length=80, blank=True)
    entity_id = models.CharField(max_length=80, blank=True)
    summary = models.CharField(max_length=250, blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["company", "created_at"], name="ops_auditev_company_8e8b0f_idx"),
            models.Index(fields=["company", "action"], name="ops_auditev_company_a73d77_idx"),
        ]


class BackupSnapshot(models.Model):
    """Point-in-time logical export metadata and payload, scoped to one company."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="backup_snapshots")
    created_by = models.ForeignKey("accounts.User", on_delete=models.SET_NULL, null=True, blank=True)
    label = models.CharField(max_length=120, blank=True)
    payload = models.JSONField(default=dict)
    record_counts = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]


class Reservation(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("confirmed", "Confirmed"),
        ("seated", "Seated"),
        ("completed", "Completed"),
        ("cancelled", "Cancelled"),
        ("no_show", "No Show"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="reservations")
    customer_name = models.CharField(max_length=200)
    customer_phone = models.CharField(max_length=32, blank=True)
    party_size = models.PositiveIntegerField(default=2)
    date = models.DateField()
    time = models.TimeField()
    duration_minutes = models.PositiveIntegerField(default=90)
    table = models.ForeignKey(Table, on_delete=models.SET_NULL, null=True, blank=True, related_name="reservations")
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="confirmed")
    special_requests = models.TextField(blank=True)
    created_by = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date", "time", "-created_at"]

    def __str__(self) -> str:
        return f"{self.customer_name} — {self.date} {self.time}"


class WaitingListEntry(models.Model):
    STATUS_CHOICES = [
        ("waiting", "Waiting"),
        ("called", "Called"),
        ("seated", "Seated"),
        ("cancelled", "Cancelled"),
        ("no_show", "No Show"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey("accounts.Company", on_delete=models.CASCADE, related_name="waitlist_entries")
    customer_name = models.CharField(max_length=200)
    customer_phone = models.CharField(max_length=32, blank=True)
    party_size = models.PositiveIntegerField(default=2)
    quoted_wait_minutes = models.PositiveIntegerField(default=15)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="waiting")
    table = models.ForeignKey(Table, on_delete=models.SET_NULL, null=True, blank=True, related_name="waitlist_entries")
    notes = models.TextField(blank=True)
    called_at = models.DateTimeField(null=True, blank=True)
    seated_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.customer_name} ({self.party_size})"


class StaffAttendance(models.Model):
    STATUS_CHOICES = [
        ("present", "Present"),
        ("absent", "Absent"),
        ("half_day", "Half Day"),
        ("leave", "Leave"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(
        "accounts.Company", on_delete=models.CASCADE, related_name="staff_attendance"
    )
    employee = models.ForeignKey(
        "accounts.User", on_delete=models.CASCADE, related_name="attendance_records"
    )
    date = models.DateField()
    status = models.CharField(
        max_length=16, choices=STATUS_CHOICES, default="present"
    )
    check_in = models.TimeField(null=True, blank=True)
    check_out = models.TimeField(null=True, blank=True)
    note = models.TextField(blank=True)
    marked_by = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = [("company", "employee", "date")]
        ordering = ["-date", "employee__full_name"]

    def __str__(self):
        return f"{self.employee.full_name} - {self.date} ({self.status})"