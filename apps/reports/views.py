from datetime import date, timedelta
from django.core.serializers.json import DjangoJSONEncoder
from django.db.models import Sum, Count, F, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
import json

from apps.accounts.permissions import HasModulePermission
from apps.sales.models import Sale, SaleLine, Payment, SaleReturn
from apps.catalog.models import Product
from apps.parties.models import Customer, Supplier
from apps.ops.models import Purchase, Expense, RegisterSession, CompanySettings, POSCounter, AuditEvent, BackupSnapshot


def _date_window(request):
    """Return a bounded date window; custom dates are inclusive and validated."""
    today = timezone.localdate()
    preset = request.query_params.get("range", "7d")
    days = {"today": 1, "7d": 7, "30d": 30, "90d": 90, "12m": 365}.get(preset, 7)
    start = today - timedelta(days=days - 1)
    raw_start, raw_end = request.query_params.get("startDate"), request.query_params.get("endDate")
    try:
        if raw_start:
            start = date.fromisoformat(raw_start)
        end = date.fromisoformat(raw_end) if raw_end else today
    except (TypeError, ValueError):
        return None, None
    if start > end or (end - start).days > 366:
        return None, None
    return start, end


def _sales_queryset(request):
    start, end = _date_window(request)
    if start is None:
        return None, None, None
    qs = Sale.objects.filter(company=request.user.company, created_at__date__gte=start, created_at__date__lte=end)
    counter_id = request.query_params.get("counterId")
    if counter_id:
        qs = qs.filter(counter_id=counter_id)
    # Cashiers are restricted to their own transactions; managers/owners can see company data.
    if request.user.role == "cashier" and not request.user.is_superuser:
        qs = qs.filter(cashier=request.user)
    return qs, start, end


class DashboardView(APIView):
    permission_module = "reports"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def get(self, request):
        sales, start_date, end_date = _sales_queryset(request)
        if sales is None:
            return Response({"detail": "Invalid date range. Use YYYY-MM-DD and a maximum one-year range."}, status=400)
        company = request.user.company
        days = max(1, (end_date - start_date).days + 1)
        total_revenue = sales.aggregate(total=Sum("total"))["total"] or 0
        total_tax = sales.aggregate(tax=Sum("tax"))["tax"] or 0
        total_transactions = sales.count()
        prev_start = start_date - timedelta(days=days)
        previous = Sale.objects.filter(company=company, created_at__date__gte=prev_start, created_at__date__lt=start_date)
        if request.user.role == "cashier" and not request.user.is_superuser:
            previous = previous.filter(cashier=request.user)
        if request.query_params.get("counterId"):
            previous = previous.filter(counter_id=request.query_params["counterId"])
        previous_revenue = previous.aggregate(total=Sum("total"))["total"] or 0
        previous_transactions = previous.count()
        sales_series = []
        for offset in range(days):
            day = start_date + timedelta(days=offset)
            daily = sales.filter(created_at__date=day)
            sales_series.append({"label": day.strftime("%b %d"), "revenue": daily.aggregate(v=Sum("total"))["v"] or 0, "transactions": daily.count()})
        categories = SaleLine.objects.filter(sale__in=sales).values("product__category__name").annotate(value=Sum("total")).order_by("-value")
        payments = Payment.objects.filter(sale__in=sales).values("method").annotate(value=Sum("amount")).order_by("-value")
        top_products = SaleLine.objects.filter(sale__in=sales).values("name", "sku").annotate(quantity=Sum("quantity"), revenue=Sum("total")).order_by("-revenue")[:5]
        top_customers = sales.filter(customer__isnull=False).values("customer__name").annotate(total=Sum("total")).order_by("-total")[:5]
        recent = sales.order_by("-created_at")[:8]
        low_stock = Product.objects.filter(company=company, reorder_level__gt=0, stock__lte=F("reorder_level")).values("id", "name", "sku", "stock", "reorder_level", "unit")[:8]
        return Response({
            "kpis": [
                {"key": "revenue", "label": "Revenue", "value": total_revenue, "previous": previous_revenue, "format": "money"},
                {"key": "transactions", "label": "Transactions", "value": total_transactions, "previous": previous_transactions, "format": "number"},
                {"key": "customers", "label": "Total Customers", "value": Customer.objects.filter(company=company).count(), "format": "number"},
                {"key": "tax", "label": "Tax Collected", "value": total_tax, "format": "money"},
            ],
            "salesSeries": sales_series,
            "categoryBreakdown": [{"name": x["product__category__name"] or "Uncategorized", "value": x["value"] or 0} for x in categories],
            "paymentBreakdown": [{"name": (x["method"] or "Other").title(), "value": x["value"] or 0} for x in payments],
            "topProducts": list(top_products),
            "topCustomers": [{"name": x["customer__name"], "total": x["total"] or 0} for x in top_customers],
            "recentSales": [{"id": str(x.id), "invoiceNo": x.invoice_no, "customerName": x.customer_name, "cashierName": x.cashier_name, "total": x.total, "status": x.status, "createdAt": x.created_at.isoformat()} for x in recent],
            "lowStock": [{"id": str(x["id"]), "name": x["name"], "sku": x["sku"], "stock": x["stock"], "reorderLevel": x["reorder_level"], "unit": x["unit"]} for x in low_stock],
            "period": {"startDate": start_date.isoformat(), "endDate": end_date.isoformat()},
        })


class ReportBaseView(APIView):
    permission_module = "reports"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def get(self, request):
        sales, start, end = _sales_queryset(request)
        if sales is None:
            return Response({"detail": "Invalid date range."}, status=400)
        return self.build_report(request, sales, start, end)


class SalesReportView(ReportBaseView):
    def build_report(self, request, sales, start, end):
        group_by = request.query_params.get("groupBy", "day")
        grouped = {}
        def add(label, revenue, quantity=0, transactions=0):
            row = grouped.setdefault(str(label or "Unassigned"), {"label": str(label or "Unassigned"), "revenue": 0, "quantity": 0, "transactions": 0})
            row["revenue"] += int(revenue or 0)
            row["quantity"] += int(quantity or 0)
            row["transactions"] += int(transactions or 0)
        if group_by in ("product", "category"):
            lines = SaleLine.objects.filter(sale__in=sales).select_related("product__category", "sale")
            for line in lines.iterator():
                label = line.name if group_by == "product" else (line.product.category.name if line.product_id and line.product.category_id else "Uncategorized")
                add(label, line.total, line.quantity, 0)
        elif group_by == "method":
            for row in Payment.objects.filter(sale__in=sales).values("method").annotate(revenue=Sum("amount")):
                add((row["method"] or "Other").title(), row["revenue"], 0, 0)
        else:
            qs = sales.order_by("created_at").values("cashier_name", "customer_name", "created_at", "total")
            for row in qs.iterator():
                if group_by == "cashier": label = row["cashier_name"] or "Unassigned"
                elif group_by == "customer": label = row["customer_name"] or "Walk-in"
                else: label = row["created_at"].date().isoformat()
                add(label, row["total"], 0, 1)
        rows = sorted(grouped.values(), key=lambda row: row["revenue"], reverse=True)
        if group_by == "day": rows.sort(key=lambda row: row["label"])
        return Response({"period": {"startDate": start.isoformat(), "endDate": end.isoformat()}, "summary": {"transactions": sales.count(), "grossSales": sales.aggregate(v=Sum("subtotal"))["v"] or 0, "discounts": sales.aggregate(v=Sum("discount"))["v"] or 0, "tax": sales.aggregate(v=Sum("tax"))["v"] or 0, "netSales": sales.aggregate(v=Sum("total"))["v"] or 0, "paid": sales.aggregate(v=Sum("paid"))["v"] or 0, "due": sales.aggregate(v=Sum("due"))["v"] or 0}, "rows": rows[:5000]})


class InventoryReportView(ReportBaseView):
    def build_report(self, request, sales, start, end):
        products = Product.objects.filter(company=request.user.company)
        category_id = request.query_params.get("categoryId")
        if category_id:
            products = products.filter(category_id=category_id)
        data = products.values("id", "name", "sku", "stock", "reorder_level", "unit", "cost_price", "sale_price").order_by("name")[:5000]
        rows = list(data)
        return Response({"period": {"startDate": start.isoformat(), "endDate": end.isoformat()}, "summary": {"products": products.count(), "stockUnits": products.aggregate(v=Sum("stock"))["v"] or 0, "lowStock": products.filter(reorder_level__gt=0, stock__lte=F("reorder_level")).count()}, "rows": rows})


class PurchasesReportView(ReportBaseView):
    def build_report(self, request, sales, start, end):
        qs = Purchase.objects.filter(company=request.user.company, created_at__date__gte=start, created_at__date__lte=end)
        return Response({"period": {"startDate": start.isoformat(), "endDate": end.isoformat()}, "summary": {"count": qs.count(), "total": qs.aggregate(v=Sum("total"))["v"] or 0, "paid": qs.aggregate(v=Sum("paid"))["v"] or 0, "due": qs.aggregate(v=Sum("due"))["v"] or 0}, "rows": list(qs.values("purchase_no", "supplier_name", "total", "paid", "due", "status", "date")[:5000])})


class ProfitReportView(ReportBaseView):
    def build_report(self, request, sales, start, end):
        # COGS is derived from the product cost at report time; historical cost snapshots are not present in this schema.
        lines = SaleLine.objects.filter(sale__in=sales).select_related("product")
        revenue = sales.aggregate(v=Sum("total"))["v"] or 0
        cogs = sum((line.product.cost_price or 0) * line.quantity for line in lines if line.product_id)
        expenses = Expense.objects.filter(company=request.user.company, date__gte=start, date__lte=end).aggregate(v=Sum("amount"))["v"] or 0
        return Response({"period": {"startDate": start.isoformat(), "endDate": end.isoformat()}, "summary": {"revenue": revenue, "estimatedCostOfGoods": cogs, "expenses": expenses, "estimatedGrossProfit": revenue - cogs, "estimatedNetProfit": revenue - cogs - expenses}, "note": "Estimated COGS uses current product cost because historical unit-cost snapshots are not stored on sale lines."})


class TaxReportView(ReportBaseView):
    def build_report(self, request, sales, start, end):
        tax = sales.aggregate(v=Sum("tax"))["v"] or 0
        lines = SaleLine.objects.filter(sale__in=sales).values("tax_rate").annotate(tax_amount=Sum("tax_amount"), taxable_sales=Sum("total"), invoices=Count("sale_id", distinct=True)).order_by("tax_rate")
        return Response({"period": {"startDate": start.isoformat(), "endDate": end.isoformat()}, "summary": {"taxCollected": tax, "transactions": sales.count()}, "rates": list(lines)})


class AuditLogView(APIView):
    permission_module = "settings"
    permission_classes = [IsAuthenticated, HasModulePermission]
    def get(self, request):
        if request.user.role not in ("owner", "admin") and not request.user.is_superuser:
            return Response({"detail": "Only company owners and admins can view audit logs."}, status=403)
        qs = AuditEvent.objects.filter(company=request.user.company).select_related("actor")
        action = request.query_params.get("action")
        if action: qs = qs.filter(action=action)
        return Response({"results": [{"id": str(x.id), "action": x.action, "entityType": x.entity_type, "entityId": x.entity_id, "summary": x.summary, "actor": x.actor.full_name if x.actor else "System", "ipAddress": x.ip_address, "createdAt": x.created_at.isoformat(), "metadata": x.metadata} for x in qs[:500]]})


class BackupView(APIView):
    permission_module = "settings"
    permission_classes = [IsAuthenticated, HasModulePermission]
    def get(self, request):
        if request.user.role not in ("owner", "admin") and not request.user.is_superuser:
            return Response({"detail": "Only company owners and admins can access backups."}, status=403)
        qs = BackupSnapshot.objects.filter(company=request.user.company)
        return Response({"results": [{"id": str(x.id), "label": x.label, "recordCounts": x.record_counts, "createdAt": x.created_at.isoformat()} for x in qs[:100]]})
    def post(self, request):
        if request.user.role not in ("owner", "admin") and not request.user.is_superuser:
            return Response({"detail": "Only company owners and admins can create backups."}, status=403)
        company = request.user.company
        # A logical snapshot is stored in the app database. It is not a substitute for an off-site DB/media backup.
        models = {
            "products": Product.objects.filter(company=company),
            "customers": Customer.objects.filter(company=company),
            "suppliers": Supplier.objects.filter(company=company),
            "sales": Sale.objects.filter(company=company),
            "purchases": Purchase.objects.filter(company=company),
            "expenses": Expense.objects.filter(company=company),
            "counters": POSCounter.objects.filter(company=company),
        }
        payload, counts = {}, {}
        for key, queryset in models.items():
            counts[key] = queryset.count()
            payload[key] = list(queryset.values()[:5000])
        settings_obj = CompanySettings.objects.filter(company=company).first()
        payload["settings"] = settings_obj.data if settings_obj else {}
        safe_payload = json.loads(json.dumps(payload, cls=DjangoJSONEncoder))
        snapshot = BackupSnapshot.objects.create(company=company, created_by=request.user, label=str(request.data.get("label", ""))[:120], payload=safe_payload, record_counts=counts)
        AuditEvent.objects.create(company=company, actor=request.user, action="backup.created", entity_type="BackupSnapshot", entity_id=str(snapshot.id), summary="Created logical company data snapshot", metadata={"recordCounts": counts})
        return Response({"id": str(snapshot.id), "label": snapshot.label, "recordCounts": counts, "createdAt": snapshot.created_at.isoformat(), "warning": "Logical snapshot stored in the same database. Configure separate off-site database and media backups for disaster recovery."}, status=status.HTTP_201_CREATED)
