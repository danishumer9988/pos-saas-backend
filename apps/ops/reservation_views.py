from rest_framework import status
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db.models import Q
from django.utils import timezone

from .models import Table, Reservation, WaitingListEntry
from .serializers import ReservationSerializer, WaitingListEntrySerializer
from .views import CompanyOwnedViewSet


class ReservationViewSet(CompanyOwnedViewSet):
    permission_module = "pos"
    queryset = Reservation.objects.all()
    serializer_class = ReservationSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        date_filter = self.request.query_params.get("date")
        status_filter = self.request.query_params.get("status")
        search = self.request.query_params.get("search", "").strip()

        if date_filter:
            qs = qs.filter(date=date_filter)
        if status_filter and status_filter != "all":
            if status_filter == "active":
                qs = qs.filter(status__in=["pending", "confirmed", "seated"])
            else:
                qs = qs.filter(status=status_filter)
        if search:
            qs = qs.filter(
                Q(customer_name__icontains=search)
                | Q(customer_phone__icontains=search)
                | Q(table__name__icontains=search)
            )
        return qs.select_related("table").order_by("date", "time", "-created_at")

    def perform_create(self, serializer):
        serializer.save(
            company=self.request.user.company,
            created_by=self.request.user.full_name,
        )

    @action(detail=True, methods=["post"])
    def seat(self, request, pk=None):
        reservation = self.get_object()
        table_id = request.data.get("tableId")
        if table_id:
            table = Table.objects.filter(id=table_id, company=request.user.company).first()
            if not table:
                return Response({"detail": "Table not found."}, status=status.HTTP_400_BAD_REQUEST)
            reservation.table = table
            table.status = "occupied"
            table.save(update_fields=["status"])
        elif reservation.table:
            reservation.table.status = "occupied"
            reservation.table.save(update_fields=["status"])

        reservation.status = "seated"
        reservation.save(update_fields=["status", "table", "updated_at"])
        return Response(self.get_serializer(reservation).data)

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        reservation = self.get_object()
        reservation.status = "completed"
        reservation.save(update_fields=["status", "updated_at"])
        if reservation.table and reservation.table.status == "occupied":
            reservation.table.status = "free"
            reservation.table.save(update_fields=["status"])
        return Response(self.get_serializer(reservation).data)


class WaitingListViewSet(CompanyOwnedViewSet):
    permission_module = "pos"
    queryset = WaitingListEntry.objects.all()
    serializer_class = WaitingListEntrySerializer

    def get_queryset(self):
        qs = super().get_queryset()
        status_filter = self.request.query_params.get("status")
        search = self.request.query_params.get("search", "").strip()

        if status_filter and status_filter != "all":
            if status_filter == "active":
                qs = qs.filter(status__in=["waiting", "called"])
            else:
                qs = qs.filter(status=status_filter)
        if search:
            qs = qs.filter(
                Q(customer_name__icontains=search)
                | Q(customer_phone__icontains=search)
                | Q(table__name__icontains=search)
            )
        return qs.select_related("table")

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)

    @action(detail=True, methods=["post"], url_path="call")
    def call_entry(self, request, pk=None):
        entry = self.get_object()
        if entry.status not in ("waiting", "called"):
            return Response({"detail": "Only waiting entries can be called."}, status=status.HTTP_400_BAD_REQUEST)
        entry.status = "called"
        entry.called_at = timezone.now()
        entry.save(update_fields=["status", "called_at", "updated_at"])
        return Response(self.get_serializer(entry).data)

    @action(detail=True, methods=["post"])
    def seat(self, request, pk=None):
        entry = self.get_object()
        table_id = request.data.get("tableId")
        if table_id:
            table = Table.objects.filter(id=table_id, company=request.user.company).first()
            if not table:
                return Response({"detail": "Table not found."}, status=status.HTTP_400_BAD_REQUEST)
            entry.table = table
            table.status = "occupied"
            table.save(update_fields=["status"])
        elif entry.table:
            entry.table.status = "occupied"
            entry.table.save(update_fields=["status"])

        entry.status = "seated"
        entry.seated_at = timezone.now()
        entry.save(update_fields=["status", "seated_at", "table", "updated_at"])
        return Response(self.get_serializer(entry).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        entry = self.get_object()
        entry.status = "cancelled"
        entry.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(entry).data)