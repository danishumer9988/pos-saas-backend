import hashlib, secrets
from django.utils import timezone
from django.db import models
from django.db import transaction
from rest_framework import status, viewsets, serializers
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from .models import ShopLocation, POSCounter, POSDevice, CashierAssignment, AuditEvent
from .counter_serializers import ShopLocationSerializer, POSCounterSerializer, CashierAssignmentSerializer


def can_manage(user):
    return user.is_superuser or user.role in ("owner", "admin", "manager")

class ShopLocationViewSet(viewsets.ModelViewSet):
    serializer_class = ShopLocationSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
    def get_queryset(self):
        return ShopLocation.objects.filter(company=self.request.user.company)
    def create(self, request, *args, **kwargs):
        if not can_manage(request.user): return Response({"detail":"You are not allowed to manage shop locations."}, status=403)
        if ShopLocation.objects.filter(company=request.user.company).exists():
            return Response({"detail":"This account currently supports one shop location. Multiple locations can be enabled in a later expansion."}, status=409)
        return super().create(request, *args, **kwargs)
    def perform_create(self, serializer): serializer.save(company=self.request.user.company, is_default=True)
    def update(self, request, *args, **kwargs):
        if not can_manage(request.user): return Response({"detail":"Permission denied."}, status=403)
        return super().update(request,*args,**kwargs)
    partial_update = update
    def destroy(self, request, *args, **kwargs): return Response({"detail":"A shop location cannot be deleted while business records exist. Deactivate it instead."}, status=409)

class POSCounterViewSet(viewsets.ModelViewSet):
    serializer_class = POSCounterSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = None
    def get_queryset(self):
        qs = POSCounter.objects.filter(company=self.request.user.company, location__is_active=True).select_related("location").prefetch_related("cashier_assignments", "devices")
        if not can_manage(self.request.user):
            now = timezone.now()
            qs = qs.filter(cashier_assignments__cashier=self.request.user, cashier_assignments__is_active=True, cashier_assignments__starts_at__lte=now).filter(models.Q(cashier_assignments__ends_at__isnull=True) | models.Q(cashier_assignments__ends_at__gt=now)).distinct()
        return qs
    def create(self, request, *args, **kwargs):
        if not can_manage(request.user): return Response({"detail":"Only an owner, admin or authorized manager can add counters."}, status=403)
        return super().create(request,*args,**kwargs)
    def perform_create(self, serializer):
        location = serializer.validated_data["location"]
        if location.company_id != self.request.user.company_id: raise serializers.ValidationError({"location":"Invalid shop location."})
        obj = serializer.save(company=self.request.user.company)
        AuditEvent.objects.create(company=self.request.user.company, actor=self.request.user, action="counter.created", entity_type="POSCounter", entity_id=str(obj.id), summary=f"Created POS counter {obj.name}")
    def update(self, request, *args, **kwargs):
        if not can_manage(request.user): return Response({"detail":"Permission denied."}, status=403)
        return super().update(request,*args,**kwargs)
    partial_update = update
    def destroy(self, request, *args, **kwargs):
        if not can_manage(request.user): return Response({"detail":"Permission denied."}, status=403)
        counter=self.get_object()
        if counter.devices.filter(is_active=True).exists() or counter.cashier_assignments.filter(is_active=True).exists():
            return Response({"detail":"Deactivate the counter and revoke active assignments/devices before deletion."},status=409)
        counter.delete(); return Response(status=204)
    @action(detail=True, methods=["post"], url_path="register-device")
    def register_device(self, request, pk=None):
        if not can_manage(request.user): return Response({"detail":"Only managers can register POS devices."},status=403)
        counter=self.get_object(); label=(request.data.get("label") or "POS terminal").strip()[:120]
        secret=secrets.token_urlsafe(36)
        device=POSDevice.objects.create(company=request.user.company,counter=counter,label=label,secret_hash=hashlib.sha256(secret.encode()).hexdigest())
        AuditEvent.objects.create(company=request.user.company, actor=request.user, action="counter.device_registered", entity_type="POSDevice", entity_id=str(device.id), summary=f"Registered {label} for {counter.name}")
        return Response({"deviceId":str(device.id),"deviceSecret":secret,"counterId":str(counter.id),"counterName":counter.name,"warning":"Store this secret securely. It is shown only once."},status=201)

class CashierAssignmentViewSet(viewsets.ModelViewSet):
    serializer_class=CashierAssignmentSerializer
    permission_classes=[IsAuthenticated]
    pagination_class=None
    def get_queryset(self): return CashierAssignment.objects.filter(company=self.request.user.company).select_related("cashier","counter")
    def create(self, request, *args, **kwargs):
        if not can_manage(request.user): return Response({"detail":"Only a manager can assign a cashier."},status=403)
        return super().create(request,*args,**kwargs)
    def perform_create(self, serializer):
        from apps.accounts.models import User
        data=serializer.validated_data; user=data["cashier"]; counter=data["counter"]
        if user.company_id != self.request.user.company_id or counter.company_id != self.request.user.company_id: raise serializers.ValidationError("Cashier and counter must belong to your company.")
        now = timezone.now()
        if not user.is_active:
            raise serializers.ValidationError({"cashier": "Inactive users cannot be assigned to a POS counter."})
        if counter.status != "active" or not counter.location.is_active:
            raise serializers.ValidationError({"counter": "Only active counters can receive cashier assignments."})
        if data["assignment_type"] == "temporary":
            if not counter.allow_temporary_cashiers:
                raise serializers.ValidationError({"assignment_type": "Temporary assignments are disabled for this counter."})
            end = data.get("ends_at")
            if not end or end <= now:
                raise serializers.ValidationError({"ends_at": "A temporary assignment must have a future expiry time."})
            starts = data.get("starts_at") or now
            if end <= starts:
                raise serializers.ValidationError({"ends_at": "Expiry must be later than the start time."})
            overlap = CashierAssignment.objects.filter(company=self.request.user.company, cashier=user, counter=counter, assignment_type="temporary", is_active=True, starts_at__lt=end).filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=starts)).exists()
            if overlap:
                raise serializers.ValidationError({"cashier": "This cashier already has an overlapping temporary assignment for this counter."})
        else:
            CashierAssignment.objects.filter(counter=counter,assignment_type="default",is_active=True).update(is_active=False,ends_at=now)
            CashierAssignment.objects.filter(cashier=user,assignment_type="default",is_active=True).update(is_active=False,ends_at=now)
        assignment = serializer.save(company=self.request.user.company,assigned_by=self.request.user,starts_at=data.get("starts_at") or now)
        AuditEvent.objects.create(company=self.request.user.company, actor=self.request.user, action=f"counter.cashier_{assignment.assignment_type}", entity_type="CashierAssignment", entity_id=str(assignment.id), summary=f"Assigned {user.full_name} to {counter.name}", metadata={"endsAt": assignment.ends_at.isoformat() if assignment.ends_at else None})
    def destroy(self, request, *args, **kwargs):
        if not can_manage(request.user): return Response({"detail":"Permission denied."},status=403)
        obj=self.get_object(); obj.is_active=False; obj.ends_at=timezone.now(); obj.save(update_fields=["is_active","ends_at"]); return Response(status=204)

class ResolvePOSDeviceView(APIView):
    permission_classes=[IsAuthenticated]
    def get(self, request):
        raw=request.headers.get("X-POS-Device-Secret", "")
        if not raw: return Response({"detail":"Device registration is required."},status=404)
        digest=hashlib.sha256(raw.encode()).hexdigest()
        device=POSDevice.objects.select_related("counter","counter__location").filter(company=request.user.company,secret_hash=digest,is_active=True,counter__status="active",counter__location__is_active=True).first()
        if not device: return Response({"detail":"This device is not registered or has been revoked."},status=403)
        device.last_seen_at=timezone.now(); device.save(update_fields=["last_seen_at"])
        allowed=CashierAssignment.objects.filter(company=request.user.company,cashier=request.user,counter=device.counter,is_active=True,starts_at__lte=timezone.now()).filter(models.Q(ends_at__isnull=True)|models.Q(ends_at__gt=timezone.now())).exists()
        if not allowed and not can_manage(request.user): return Response({"detail":"You are not assigned to this counter."},status=403)
        return Response({"counterId":str(device.counter_id),"counterName":device.counter.name,"locationId":str(device.counter.location_id),"deviceId":str(device.id),"identification":"registered_device"})

class SelectPOSCounterView(APIView):
    permission_classes=[IsAuthenticated]
    def post(self, request):
        counter=POSCounter.objects.filter(id=request.data.get("counterId"),company=request.user.company,status="active",location__is_active=True).first()
        if not counter: return Response({"detail":"Counter not found or inactive."},status=404)
        now=timezone.now()
        assigned=CashierAssignment.objects.filter(company=request.user.company,cashier=request.user,counter=counter,is_active=True,starts_at__lte=now).filter(models.Q(ends_at__isnull=True)|models.Q(ends_at__gt=now)).exists()
        if not assigned and not can_manage(request.user): return Response({"detail":"You are not authorized to use this counter."},status=403)
        return Response({"counterId":str(counter.id),"counterName":counter.name,"locationId":str(counter.location_id),"identification":"manual_authorized_selection"})

