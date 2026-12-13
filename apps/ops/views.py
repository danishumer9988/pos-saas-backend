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
from .models import CompanySettings, Floor, Table, Notification, Purchase, Expense, RegisterSession, RegisterCashMovement, RegisterHandover, POSCounter, CashierAssignment, AuditEvent
from .serializers import FloorSerializer, TableSerializer, NotificationSerializer, PurchaseSerializer, ExpenseSerializer, RegisterSessionSerializer, RegisterCashMovementSerializer, RegisterHandoverSerializer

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
        with transaction.atomic():
            expense = serializer.save()
            if str(expense.payment_method or "").lower() == "cash":
                sessions = RegisterSession.objects.select_for_update().filter(
                    company=self.request.user.company, cashier=self.request.user, status="open",
                )
                counter_id = self.request.headers.get("X-POS-Counter-ID")
                if counter_id:
                    sessions = sessions.filter(counter_id=counter_id)
                if sessions.count() == 1:
                    session = sessions.first()
                    session.expenses += expense.amount
                    session.save(update_fields=["expenses"])
                    AuditEvent.objects.create(
                        company=self.request.user.company, actor=self.request.user,
                        action="register.cash_expense", entity_type="Expense",
                        entity_id=str(expense.id),
                        summary=f"Recorded cash expense {expense.amount} against {session.register_name}",
                        metadata={"registerSessionId": str(session.id), "reference": expense.reference},
                    )

class RegisterViewSet(CompanyOwnedViewSet):
    permission_module = "register"
    queryset = RegisterSession.objects.all().order_by("-opened_at")
    serializer_class = RegisterSessionSerializer

    def get_queryset(self):
        qs = super().get_queryset().select_related("counter", "cashier")
        counter_id = self.request.query_params.get("counterId") or self.request.headers.get("X-POS-Counter-ID")
        if counter_id:
            qs = qs.filter(counter_id=counter_id)
        if self.action == "current":
            qs = qs.filter(status="open")
        return qs

    @staticmethod
    def _manager(user):
        return user.is_superuser or user.role in ("owner", "admin", "manager")

    def _active_assignment(self, user, counter):
        from django.db.models import Q
        now = timezone.now()
        return CashierAssignment.objects.filter(
            company=user.company, cashier=user, counter=counter,
            is_active=True, starts_at__lte=now,
        ).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now)).exists()

    def create(self, request, *args, **kwargs):
        counter_id = request.data.get("counterId") or request.headers.get("X-POS-Counter-ID")
        if not counter_id:
            return Response({"detail": "Select an assigned POS counter before opening a register."}, status=400)
        counter = POSCounter.objects.filter(
            id=counter_id, company=request.user.company, status="active",
            location__is_active=True,
        ).first()
        if not counter:
            return Response({"detail": "Invalid or inactive POS counter."}, status=400)
        if not self._active_assignment(request.user, counter) and not self._manager(request.user):
            return Response({"detail": "You are not assigned to this POS counter."}, status=403)
        with transaction.atomic():
            if RegisterSession.objects.select_for_update().filter(company=request.user.company, counter=counter, status="open").exists():
                return Response({"detail": "This POS counter already has an open register session. Close it or complete a cashier handover first."}, status=409)
            try:
                opening_cash = int(request.data.get("openingCash", 0))
            except (TypeError, ValueError):
                return Response({"detail": "Opening cash must be a valid whole amount."}, status=400)
            if opening_cash < 0:
                return Response({"detail": "Opening cash cannot be negative."}, status=400)
            session = RegisterSession.objects.create(
                company=request.user.company, counter=counter, cashier=request.user,
                cashier_name=request.user.full_name, register_name=counter.name,
                opening_cash=opening_cash,
                note=str(request.data.get("note") or ""),
            )
        return Response(self.get_serializer(session).data, status=201)

    @action(detail=False, methods=["get"], url_path="current")
    def current(self, request):
        qs = self.get_queryset().filter(status="open")
        if not (request.query_params.get("counterId") or request.headers.get("X-POS-Counter-ID")):
            qs = qs.filter(cashier=request.user)
        session = qs.first()
        if not session:
            return Response(None)
        return Response(self.get_serializer(session).data)

    @action(detail=True, methods=["get", "post"], url_path="cash-movements")
    def cash_movements(self, request, pk=None):
        session = self.get_object()
        if request.method == "GET":
            return Response(RegisterCashMovementSerializer(session.cash_movements.select_related("created_by"), many=True).data)
        if session.status != "open":
            return Response({"detail": "Cash movements can only be recorded on an open register."}, status=409)
        if session.cashier_id != request.user.id and not self._manager(request.user):
            return Response({"detail": "Only the active cashier or a manager can record cash movements."}, status=403)
        serializer = RegisterCashMovementSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        amount = serializer.validated_data["amount"]
        reason = serializer.validated_data["reason"].strip()
        if amount <= 0:
            return Response({"detail": "Amount must be greater than zero."}, status=400)
        if not reason:
            return Response({"detail": "A reason is required for every cash movement."}, status=400)
        with transaction.atomic():
            session = RegisterSession.objects.select_for_update().get(pk=session.pk, company=request.user.company)
            if session.status != "open":
                return Response({"detail": "This register is already closed."}, status=409)
            movement = serializer.save(company=request.user.company, session=session, created_by=request.user)
            field = "cash_in" if movement.direction == "in" else "cash_out"
            setattr(session, field, getattr(session, field) + amount)
            session.save(update_fields=[field])
            AuditEvent.objects.create(
                company=request.user.company, actor=request.user,
                action=f"register.cash_{movement.direction}", entity_type="RegisterSession",
                entity_id=str(session.id),
                summary=f"Recorded {movement.direction} of {movement.amount} on {session.register_name}",
                metadata={"movementId": str(movement.id), "reason": movement.reason},
            )
        return Response(RegisterCashMovementSerializer(movement).data, status=201)

    @action(detail=True, methods=["post"], url_path="handover")
    def handover(self, request, pk=None):
        from apps.accounts.models import User
        session = self.get_object()
        if session.status != "open":
            return Response({"detail": "Only an open register can be handed over."}, status=409)
        if not self._manager(request.user):
            return Response({"detail": "Only an owner, admin or authorized manager can hand over a register."}, status=403)
        cashier_id = request.data.get("cashierId")
        cashier = User.objects.filter(id=cashier_id, company=request.user.company, is_active=True).first()
        if not cashier:
            return Response({"detail": "Select an active cashier from this company."}, status=400)
        if cashier.id == session.cashier_id:
            return Response({"detail": "The selected cashier is already responsible for this register."}, status=400)
        if not self._active_assignment(cashier, session.counter):
            return Response({"detail": "Assign the new cashier to this POS counter before handing over the register."}, status=403)
        with transaction.atomic():
            session = RegisterSession.objects.select_for_update().get(pk=session.pk, company=request.user.company, status="open")
            handover = RegisterHandover.objects.create(
                company=request.user.company, session=session,
                from_cashier=session.cashier, to_cashier=cashier,
                note=str(request.data.get("note") or ""),
            )
            session.cashier = cashier
            session.cashier_name = cashier.full_name
            session.save(update_fields=["cashier", "cashier_name"])
            AuditEvent.objects.create(
                company=request.user.company, actor=request.user,
                action="register.cashier_handover", entity_type="RegisterSession",
                entity_id=str(session.id),
                summary=f"Handed over {session.register_name} to {cashier.full_name}",
                metadata={"fromCashierId": str(handover.from_cashier_id), "toCashierId": str(cashier.id)},
            )
        return Response({
            "session": self.get_serializer(session).data,
            "handover": RegisterHandoverSerializer(handover).data,
        }, status=200)

    @action(detail=True, methods=["get"], url_path="handovers")
    def handovers(self, request, pk=None):
        session = self.get_object()
        return Response(RegisterHandoverSerializer(session.handovers.select_related("from_cashier", "to_cashier"), many=True).data)

    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request, pk=None):
        with transaction.atomic():
            session = RegisterSession.objects.select_for_update().filter(pk=pk, company=request.user.company).first()
            if not session:
                return Response({"detail": "Register session not found."}, status=404)
            if session.status != "open":
                return Response({"detail": "Register session is already closed."}, status=409)
            if session.cashier_id != request.user.id and not self._manager(request.user):
                return Response({"detail": "Only the active cashier or a manager can close this register."}, status=403)
            counted = request.data.get("countedCash")
            try:
                counted = int(counted)
            except (TypeError, ValueError):
                return Response({"detail": "Counted cash must be a valid whole amount."}, status=400)
            if counted < 0:
                return Response({"detail": "Counted cash cannot be negative."}, status=400)
            session.counted_cash = counted
            session.note = request.data.get("note", session.note)
            session.status = "closed"
            session.closed_at = timezone.now()
            session.save(update_fields=["counted_cash", "note", "status", "closed_at"])
        return Response(self.get_serializer(session).data)
