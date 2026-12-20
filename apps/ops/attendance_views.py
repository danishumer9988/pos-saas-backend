from django.db import transaction
from rest_framework import serializers, viewsets
from rest_framework.permissions import IsAuthenticated

from apps.accounts.models import User
from apps.accounts.permissions import HasModulePermission

from .models import StaffAttendance


class StaffAttendanceSerializer(serializers.ModelSerializer):
    employeeId = serializers.UUIDField(source="employee.id", read_only=True)
    employeeName = serializers.CharField(source="employee.full_name", read_only=True)
    employeeRole = serializers.CharField(source="employee.role", read_only=True)
    checkIn = serializers.TimeField(source="check_in", required=False, allow_null=True)
    checkOut = serializers.TimeField(source="check_out", required=False, allow_null=True)
    markedBy = serializers.CharField(source="marked_by", read_only=True)
    createdAt = serializers.DateTimeField(source="created_at", read_only=True)
    updatedAt = serializers.DateTimeField(source="updated_at", read_only=True)

    class Meta:
        model = StaffAttendance
        fields = [
            "id",
            "employeeId",
            "employeeName",
            "employeeRole",
            "date",
            "status",
            "checkIn",
            "checkOut",
            "note",
            "markedBy",
            "createdAt",
            "updatedAt",
        ]


class StaffAttendanceViewSet(viewsets.ModelViewSet):
    permission_module = "employees"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = StaffAttendanceSerializer
    pagination_class = None

    def get_queryset(self):
        qs = (
            StaffAttendance.objects.filter(company=self.request.user.company)
            .select_related("employee")
            .order_by("-date", "employee__full_name")
        )
        date_param = self.request.query_params.get("date")
        employee_id = self.request.query_params.get("employeeId")
        status_param = self.request.query_params.get("status")
        if date_param:
            qs = qs.filter(date=date_param)
        if employee_id:
            qs = qs.filter(employee_id=employee_id)
        if status_param and status_param != "all":
            qs = qs.filter(status=status_param)
        return qs

    def create(self, request, *args, **kwargs):
        data = request.data
        employee_id = data.get("employeeId")
        date_val = data.get("date")
        status_val = data.get("status") or "present"

        if not employee_id:
            return self._bad_request("Employee is required.")
        if not date_val:
            return self._bad_request("Date is required.")

        employee = User.objects.filter(
            id=employee_id, company=request.user.company
        ).first()
        if not employee:
            return self._bad_request("Employee not found in this company.")

        with transaction.atomic():
            record, created = StaffAttendance.objects.update_or_create(
                company=request.user.company,
                employee=employee,
                date=date_val,
                defaults={
                    "status": status_val,
                    "check_in": data.get("checkIn") or None,
                    "check_out": data.get("checkOut") or None,
                    "note": data.get("note") or "",
                    "marked_by": request.user.full_name,
                },
            )
        return self._ok(record, status_code=201 if created else 200)

    def partial_update(self, request, *args, **kwargs):
        instance = self.get_object()
        data = request.data
        if "status" in data and data["status"]:
            instance.status = data["status"]
        if "checkIn" in data:
            instance.check_in = data.get("checkIn") or None
        if "checkOut" in data:
            instance.check_out = data.get("checkOut") or None
        if "note" in data:
            instance.note = data.get("note") or ""
        instance.marked_by = request.user.full_name
        instance.save()
        return self._ok(instance)

    def _ok(self, instance, status_code=200):
        from rest_framework.response import Response

        return Response(
            self.get_serializer(instance).data,
            status=status_code,
        )

    def _bad_request(self, detail):
        from rest_framework.response import Response
        from rest_framework import status as drf_status

        return Response({"detail": detail}, status=drf_status.HTTP_400_BAD_REQUEST)