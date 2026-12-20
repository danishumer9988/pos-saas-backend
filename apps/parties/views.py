from apps.accounts.permissions import HasModulePermission
import re
from django.db.models import Q
from rest_framework import viewsets, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from .models import Customer, Supplier
from .serializers import CustomerSerializer, SupplierSerializer


class CustomerViewSet(viewsets.ModelViewSet):
    permission_module = "customers"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = CustomerSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Customer.objects.filter(company=self.request.user.company)
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(name__icontains=search)
                | Q(phone__icontains=search)
                | Q(email__icontains=search)
                | Q(code__icontains=search)
            )
        status_param = self.request.query_params.get("status")
        if status_param and status_param != "all":
            qs = qs.filter(status=status_param)
        return qs

    def create(self, request, *args, **kwargs):
        company = request.user.company
        phone = request.data.get("phone", "")
        name = request.data.get("name", "")

        clean_phone = re.sub(r'\D', '', phone)
        last_10 = clean_phone[-10:] if len(clean_phone) >= 10 else clean_phone

        if last_10:
            existing = Customer.objects.filter(company=company, phone__endswith=last_10).first()
            if existing:
                if name and existing.name != name:
                    existing.name = name
                    existing.save()
                return Response(CustomerSerializer(existing).data, status=status.HTTP_200_OK)

        count = Customer.objects.filter(company=company).count() + 1
        code = f"CUS-{count:04d}"

        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(company=company, code=code)
        return Response(serializer.data, status=status.HTTP_201_CREATED)


class SupplierViewSet(viewsets.ModelViewSet):
    permission_module = "suppliers"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = SupplierSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Supplier.objects.filter(company=self.request.user.company)
        search = self.request.query_params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(company_name__icontains=search)
                | Q(name__icontains=search)
                | Q(phone__icontains=search)
                | Q(email__icontains=search)
                | Q(tax_number__icontains=search)
            )
        status_param = self.request.query_params.get("status")
        if status_param and status_param != "all":
            qs = qs.filter(status=status_param)
        return qs

    def perform_create(self, serializer):
        serializer.save(company=self.request.user.company)