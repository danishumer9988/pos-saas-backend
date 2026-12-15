from __future__ import annotations
from apps.accounts.permissions import HasModulePermission

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from django.db import transaction
from django.utils import timezone

from .defaults import empty_settings
from .models import CompanySettings, Floor, Table, Notification, Purchase, Expense, RegisterSession
from .serializers import FloorSerializer, TableSerializer, NotificationSerializer, PurchaseSerializer, ExpenseSerializer, RegisterSessionSerializer

SECTIONS = (
    "business", "locale", "pos", "receipt", "tax",
    "payments", "notifications", "printer",
)

class SettingsView(APIView):
    permission_module = "settings"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def get(self, request):
        company = request.user.company
        try:
            settings = CompanySettings.objects.get(company=company)
            data = settings.data
        except CompanySettings.DoesNotExist:
            data = {}

        merged = empty_settings(company.name)
        if data:
            for section in SECTIONS:
                if section in data:
                    merged[section] = {**merged[section], **data[section]}

        if not merged["business"].get("name"):
            merged["business"]["name"] = company.name

        return Response(merged)

    def patch(self, request):
        if request.user.role not in ("owner", "admin"):
            return Response({"detail": "Only the owner or an admin can change business settings."}, status=403)
        company = request.user.company
        settings, _ = CompanySettings.objects.get_or_create(
            company=company,
            defaults={"data": empty_settings(company.name)},
        )
        current = dict(settings.data)
        for section in SECTIONS:
            if section in request.data:
                current[section] = {**current.get(section, {}), **request.data[section]}
        settings.data = current
        settings.save(update_fields=["data"])
        return Response(current)

class FloorViewSet(viewsets.ModelViewSet):
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = FloorSerializer
    pagination_class = None

    def get_queryset(self):
        return Floor.objects.filter(company=self.request.user.company)

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)

class TableViewSet(viewsets.ModelViewSet):
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = TableSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Table.objects.filter(company=self.request.user.company)
        floor_id = self.request.query_params.get("floor")
        if floor_id:
            qs = qs.filter(floor_id=floor_id)
        return qs

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)

class NotificationViewSet(viewsets.ModelViewSet):
    permission_module = "notifications"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = NotificationSerializer
    pagination_class = None

    def get_queryset(self):
        return Notification.objects.filter(company=self.request.user.company).order_by('-created_at')

    @action(detail=False, methods=['patch'], url_path='read-all')
    def read_all(self, request):
        Notification.objects.filter(company=request.user.company, read=False).update(read=True)
        return Response({"status": "ok"})

class CompanyOwnedViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated, HasModulePermission]
    pagination_class = None
    def get_queryset(self):
        return self.queryset.filter(company=self.request.user.company)

class PurchaseViewSet(CompanyOwnedViewSet):
    permission_module = "purchases"
    queryset = Purchase.objects.all().order_by("-created_at")
    serializer_class = PurchaseSerializer
    def get_queryset(self):
        qs = super().get_queryset()
        search = self.request.query_params.get("search")
        status_filter = self.request.query_params.get("status")
        supplier_id = self.request.query_params.get("supplierId")
        if search: qs = qs.filter(purchase_no__icontains=search) | qs.filter(supplier_name__icontains=search)
        if status_filter and status_filter != "all": qs = qs.filter(status=status_filter)
        if supplier_id: qs = qs.filter(supplier_id=supplier_id)
        return qs
    def perform_create(self, serializer):
        with transaction.atomic():
            serializer.save()

class ExpenseViewSet(CompanyOwnedViewSet):
    permission_module = "expenses"
    queryset = Expense.objects.all().order_by("-date", "-created_at")
    serializer_class = ExpenseSerializer
    def get_queryset(self):
        qs = super().get_queryset()
        category = self.request.query_params.get("category")
        search = self.request.query_params.get("search")
        if category and category != "all": qs = qs.filter(category=category)
        if search: qs = qs.filter(description__icontains=search)
        return qs
    def perform_create(self, serializer):
        serializer.save()

class RegisterViewSet(CompanyOwnedViewSet):
    permission_module = "register"
    queryset = RegisterSession.objects.all().order_by("-opened_at")
    serializer_class = RegisterSessionSerializer
    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "current": return qs.filter(status="open")
        return qs
    def create(self, request, *args, **kwargs):
        company = request.user.company
        name = request.data.get("registerName", "").strip()
        if not name:
            return Response({"detail": "Register name is required."}, status=400)
        if RegisterSession.objects.filter(company=company, register_name=name, status="open").exists():
            return Response({"detail": "This register already has an open session."}, status=409)
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        cashier_id = serializer.validated_data.get("cashier_id")
        from apps.accounts.models import User
        cashier = User.objects.filter(id=cashier_id, company=company).first() if cashier_id else request.user
        if not cashier:
            return Response({"detail": "Cashier does not belong to this company."}, status=400)
        counter_id = serializer.validated_data.get("counter_id")
        counter = None
        if counter_id:
            from .models import POSCounter, CashierAssignment
            from django.db.models import Q
            counter = POSCounter.objects.filter(id=counter_id, company=company, status="active", location__is_active=True).first()
            if not counter:
                return Response({"detail": "Invalid or inactive POS counter."}, status=400)
            allowed = CashierAssignment.objects.filter(company=company, cashier=cashier, counter=counter, is_active=True).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now())).exists()
            if not allowed and request.user.role not in ("owner", "admin", "manager") and not request.user.is_superuser:
                return Response({"detail": "Cashier is not assigned to this counter."}, status=403)
        serializer.validated_data.pop("cashier_id", None)
        session = serializer.save(company=company, counter=counter, cashier=cashier, cashier_name=request.data.get("cashierName") or cashier.full_name)
        return Response(self.get_serializer(session).data, status=201)
    @action(detail=False, methods=["get"], url_path="current")
    def current(self, request):
        session = self.get_queryset().filter(status="open").first()
        if not session: return Response(None)
        return Response(self.get_serializer(session).data)
    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request, pk=None):
        session = self.get_object()
        if session.status != "open": return Response({"detail": "Register session is already closed."}, status=409)
        counted = request.data.get("countedCash")
        if counted is None: return Response({"detail": "Counted cash is required."}, status=400)
        try: counted = int(counted)
        except (TypeError, ValueError): return Response({"detail": "Counted cash must be a whole number."}, status=400)
        session.counted_cash = counted
        session.note = request.data.get("note", "")
        session.status = "closed"
        session.closed_at = timezone.now()
        session.save(update_fields=["counted_cash", "note", "status", "closed_at"])
        return Response(self.get_serializer(session).data)
