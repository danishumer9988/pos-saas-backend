from django.db.models import Count, Max, Q, Sum
from rest_framework import serializers

from apps.sales.models import Sale
from .models import Customer, Supplier


def _camelize(key: str) -> str:
    parts = key.split('_')
    return parts[0] + ''.join(p.title() for p in parts[1:])


def _add_camel_aliases(data: dict) -> dict:
    for key in list(data.keys()):
        if '_' in key:
            alias = _camelize(key)
            if alias not in data:
                data[alias] = data[key]
    return data


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = "__all__"

    def get_fields(self):
        fields = super().get_fields()
        if 'company' in fields:
            fields['company'].read_only = True
        # Auto-managed / optional fields — creation payloads don't send these.
        for fname in (
            'code', 'customer_code',
            'total_purchases', 'purchase_count', 'last_purchase_at',
            'outstanding', 'credit_limit',
            'status', 'is_active',
        ):
            if fname in fields:
                fields[fname].required = False
        return fields

    def _sales_qs(self, obj: Customer):
        q = Q(customer=obj)
        phone = getattr(obj, "phone", "") or ""
        if phone:
            q |= Q(customer__isnull=True, customer_phone=phone)
        return Sale.objects.filter(company_id=obj.company_id).filter(q)

    def _totals(self, obj: Customer):
        cache = getattr(obj, "_customer_totals_cache", None)
        if cache is not None:
            return cache
        agg = self._sales_qs(obj).aggregate(
            total=Sum("total"),
            paid=Sum("paid"),
            due=Sum("due"),
            last=Max("created_at"),
            count=Count("id"),
        )
        totals = {
            "total": int(agg.get("total") or 0),
            "paid": int(agg.get("paid") or 0),
            "due": int(agg.get("due") or 0),
            "last": agg.get("last"),
            "count": int(agg.get("count") or 0),
        }
        obj._customer_totals_cache = totals
        return totals

    def to_representation(self, instance):
        data = super().to_representation(instance)
        _add_camel_aliases(data)

        t = self._totals(instance)

        stored_total = int(getattr(instance, "total_purchases", 0) or 0)
        stored_count = int(getattr(instance, "purchase_count", 0) or 0)
        stored_outstanding = int(getattr(instance, "outstanding", 0) or 0)
        last = t["last"] or getattr(instance, "last_purchase_at", None)

        total_purchases = t["total"] if t["total"] > 0 else stored_total
        paid = t["paid"]
        due = t["due"] if t["due"] > 0 else stored_outstanding
        count = t["count"] if t["count"] > 0 else stored_count

        data["total_purchases"] = total_purchases
        data["totalPurchases"] = total_purchases
        data["paid"] = paid
        data["total_paid"] = paid
        data["totalPaid"] = paid
        data["outstanding"] = due
        data["purchase_count"] = count
        data["purchaseCount"] = count
        data["last_purchase_at"] = last.isoformat() if last else None
        data["lastPurchaseAt"] = data["last_purchase_at"]

        if "code" in data:
            data["customerCode"] = data["code"]
        elif "customer_code" in data:
            data["customerCode"] = data["customer_code"]

        if "is_active" in data:
            data["status"] = "active" if data["is_active"] else "inactive"
        elif "status" not in data:
            data["status"] = "active"

        if "created_at" in data:
            data["createdAt"] = data["created_at"]

        return data

    def validate_phone(self, value):
        if value:
            company = self.context["request"].user.company
            qs = Customer.objects.filter(company=company, phone=value.strip())
            if self.instance:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise serializers.ValidationError("A customer with this phone already exists.")
        return value.strip() if value else ""


class SupplierSerializer(serializers.ModelSerializer):
    class Meta:
        model = Supplier
        fields = "__all__"

    def get_fields(self):
        fields = super().get_fields()
        if 'company' in fields:
            fields['company'].read_only = True
        for fname in (
            'code', 'supplier_code',
            'outstanding', 'balance', 'total_purchases', 'purchase_count',
            'status', 'is_active',
        ):
            if fname in fields:
                fields[fname].required = False
        return fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        _add_camel_aliases(data)
        if "created_at" in data and "createdAt" not in data:
            data["createdAt"] = data["created_at"]
        if "code" in data and "supplierCode" not in data:
            data["supplierCode"] = data["code"]
        if "supplier_code" in data and "supplierCode" not in data:
            data["supplierCode"] = data["supplier_code"]
        if "is_active" in data and "status" not in data:
            data["status"] = "active" if data["is_active"] else "inactive"
        return data