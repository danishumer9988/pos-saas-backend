from __future__ import annotations

import uuid

from django.contrib.auth.models import AbstractBaseUser, BaseUserManager, PermissionsMixin
from django.db import models
from django.utils.text import slugify


class Company(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=80, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_verified = models.BooleanField(default=False, verbose_name="Payment verified / POS activated")
    verified_at = models.DateTimeField(null=True, blank=True)
    subscription_status = models.CharField(
        max_length=16,
        choices=[("pending", "Pending"), ("active", "Active"), ("suspended", "Suspended"), ("expired", "Expired")],
        default="pending",
    )
    pricing_model = models.CharField(
        max_length=16,
        choices=[("company", "Company-wide"), ("counter", "Per POS counter"), ("hybrid", "Hybrid")],
        default="company",
    )
    company_price = models.PositiveBigIntegerField(default=0, help_text="Admin-managed amount in the smallest currency unit (PKR: Rs. 1,000.00 = 100000 paisa).")
    counter_price = models.PositiveBigIntegerField(default=0, help_text="Admin-managed amount per POS counter in the smallest currency unit.")
    subscription_starts_at = models.DateField(null=True, blank=True)
    subscription_ends_at = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "companies"

    def __str__(self) -> str:
        return self.name

    @classmethod
    def create_with_unique_slug(cls, name: str) -> "Company":
        base = slugify(name)[:70] or "company"
        slug = base
        i = 1
        while cls.objects.filter(slug=slug).exists():
            i += 1
            slug = f"{base}-{i}"[:80]
        return cls.objects.create(name=name, slug=slug)


ROLE_CHOICES = [
    ("owner", "Owner"),
    ("admin", "Admin"),
    ("manager", "Manager"),
    ("cashier", "Cashier"),
    ("inventory_manager", "Inventory Manager"),
    ("accountant", "Accountant"),
    ("supervisor", "Supervisor"),
]


class UserManager(BaseUserManager):
    def create_user(self, email: str, password: str | None = None, **extra) -> "User":
        if not email:
            raise ValueError("Email is required.")
        email = self.normalize_email(email).lower()
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email: str, password: str | None = None, **extra) -> "User":
        company, _ = Company.objects.get_or_create(
            slug="admin", defaults={"name": "Admin"}
        )
        extra.setdefault("company", company)
        extra.setdefault("full_name", "Administrator")
        extra.setdefault("role", "owner")
        extra.setdefault("is_staff", True)
        extra.setdefault("is_superuser", True)
        extra.setdefault("is_active", True)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="users")
    email = models.EmailField(unique=True)
    full_name = models.CharField(max_length=200)
    phone = models.CharField(max_length=32, blank=True)
    role = models.CharField(max_length=32, choices=ROLE_CHOICES, default="cashier")
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)
    last_active_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS: list[str] = []

    objects = UserManager()

    def __str__(self) -> str:
        return self.email

    @property
    def username(self) -> str:
        return self.email.split("@")[0]