from datetime import timedelta
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.utils.text import slugify
from django.db.models import Count, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView
from apps.accounts.models import Company, User
from apps.ops.models import POSCounter, ShopLocation, AuditEvent
from apps.sales.models import Sale
from .models import PaymentRecord
from .serializers import CompanySerializer, PlatformUserSerializer, PaymentRecordSerializer


class IsPlatformSuperAdmin(permissions.BasePermission):
    message = "Only the platform Super Admin can access this area."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.is_superuser)


class PlatformAdminViewSet(viewsets.ModelViewSet):
    permission_classes = [IsPlatformSuperAdmin]


class CompanyViewSet(PlatformAdminViewSet):
    serializer_class = CompanySerializer
    queryset = Company.objects.exclude(slug="admin").annotate(counters_count=Count("pos_counters", distinct=True), shop_locations_count=Count("shop_locations", distinct=True), users_count=Count("users", distinct=True)).order_by("-created_at")

    def create(self, request, *args, **kwargs):
        owner_name = str(request.data.get("owner_name", "")).strip()
        owner_email = str(request.data.get("owner_email", "")).strip().lower()
        owner_password = str(request.data.get("owner_password", ""))
        if not owner_name or not owner_email or not owner_password:
            return Response({"detail": "Company owner name, email and password are required."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_email(owner_email)
        except DjangoValidationError:
            return Response({"detail": "Enter a valid owner email address."}, status=status.HTTP_400_BAD_REQUEST)
        if User.objects.filter(email__iexact=owner_email).exists():
            return Response({"detail": "A user with this email already exists."}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(owner_password)
        except DjangoValidationError as exc:
            return Response({"detail": "The owner password does not meet the security requirements.", "field_errors": {"owner_password": exc.messages}}, status=status.HTTP_400_BAD_REQUEST)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        name = serializer.validated_data["name"]
        base = slugify(name)[:70] or "company"
        slug, index = base, 1
        while Company.objects.filter(slug=slug).exists():
            index += 1
            slug = f"{base}-{index}"[:80]
        with transaction.atomic():
            company = serializer.save(slug=slug)
            User.objects.create_user(email=owner_email, password=owner_password, company=company, full_name=owner_name, role="owner", is_active=True)
        headers = self.get_success_headers(serializer.data)
        return Response(self.get_serializer(company).data, status=status.HTTP_201_CREATED, headers=headers)


class PlatformUserViewSet(PlatformAdminViewSet):
    serializer_class = PlatformUserSerializer
    queryset = User.objects.select_related("company").filter(is_superuser=False).exclude(company__slug="admin").order_by("-created_at")
    filterset_fields = ["company", "role", "is_active"]

    def perform_update(self, serializer):
        old_role = serializer.instance.role
        user = serializer.save()
        new_role = user.role
        if old_role != new_role:
            AuditEvent.objects.create(company=user.company, actor=self.request.user, action="platform.user_role_changed", entity_type="User", entity_id=str(user.id), summary=f"Changed role for {user.email}", metadata={"from": old_role, "to": new_role})


class PaymentRecordViewSet(PlatformAdminViewSet):
    serializer_class = PaymentRecordSerializer
    queryset = PaymentRecord.objects.select_related("company", "recorded_by").exclude(company__slug="admin")

    def perform_create(self, serializer):
        serializer.save(recorded_by=self.request.user)


class PlatformOverviewView(APIView):
    permission_classes = [IsPlatformSuperAdmin]

    def get(self, request):
        today = timezone.localdate()
        companies = Company.objects.exclude(slug="admin")
        payments = PaymentRecord.objects.exclude(company__slug="admin")
        sales = Sale.objects.exclude(company__slug="admin")
        sales_trend = (sales.filter(created_at__gte=timezone.now() - timedelta(days=180))
                       .annotate(month=TruncMonth("created_at")).values("month")
                       .annotate(total=Sum("total")).order_by("month"))
        return Response({
            "companies_total": companies.count(),
            "companies_active": companies.filter(is_verified=True, subscription_status="active").count(),
            "companies_pending": companies.filter(subscription_status="pending").count(),
            "companies_suspended": companies.filter(subscription_status="suspended").count(),
            "shops_total": ShopLocation.objects.exclude(company__slug="admin").count(),
            "counters_total": POSCounter.objects.exclude(company__slug="admin").count(),
            "counters_active": POSCounter.objects.filter(status="active").exclude(company__slug="admin").count(),
            "users_total": User.objects.filter(is_superuser=False).exclude(company__slug="admin").count(),
            "users_active": User.objects.filter(is_active=True, is_superuser=False).exclude(company__slug="admin").count(),
            "sales_total": sales.aggregate(value=Sum("total"))["value"] or 0,
            "sales_today": sales.filter(created_at__date=today).aggregate(value=Sum("total"))["value"] or 0,
            "sales_trend": [{"month": row["month"].strftime("%b %Y"), "total": row["total"] or 0} for row in sales_trend],
            "payments_paid": payments.filter(status="paid").aggregate(value=Sum("amount"))["value"] or 0,
            "payments_pending": payments.filter(status__in=["pending", "overdue"]).aggregate(value=Sum("amount"))["value"] or 0,
            "recent_companies": CompanySerializer(companies.annotate(counters_count=Count("pos_counters", distinct=True), shop_locations_count=Count("shop_locations", distinct=True), users_count=Count("users", distinct=True)).order_by("-created_at")[:6], many=True).data,
            "recent_payments": PaymentRecordSerializer(payments.select_related("company")[:6], many=True).data,
        })
