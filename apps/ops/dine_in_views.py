from __future__ import annotations

from collections import defaultdict

from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import HasModulePermission
from apps.sales.models import Order

from .models import AuditEvent, Table


CLOSED_STATUSES = ("completed", "cancelled")
DINE_IN_TYPE = "dine_in"


def _order_summary(order: Order, now) -> dict:
    active_items = [
        item for item in order.items.all()
        if not getattr(item, "is_removed", False)
    ]
    items_count = sum(int(item.quantity or 0) for item in active_items)
    lines_count = len(active_items)
    elapsed_minutes = 0
    if getattr(order, "created_at", None):
        elapsed_minutes = int(max(0, (now - order.created_at).total_seconds()) // 60)
    return {
        "id": str(order.id),
        "order_no": order.order_no,
        "status": order.status,
        "total": int(order.total or 0),
        "subtotal": int(getattr(order, "subtotal", 0) or 0),
        "discount": int(getattr(order, "discount", 0) or 0),
        "tax": int(getattr(order, "tax", 0) or 0),
        "customer_name": getattr(order, "customer_name", "") or "",
        "customer_phone": getattr(order, "customer_phone", "") or "",
        "note": getattr(order, "note", "") or "",
        "table_id": str(order.table_id) if getattr(order, "table_id", None) else None,
        "table_name": getattr(order, "table_name", "") or "",
        "items_count": items_count,
        "lines_count": lines_count,
        "elapsed_minutes": elapsed_minutes,
        "created_at": order.created_at.isoformat() if getattr(order, "created_at", None) else None,
        "items": [
            {
                "id": str(item.id),
                "name": item.name,
                "sku": item.sku,
                "quantity": int(item.quantity or 0),
                "unit_price": int(item.unit_price or 0),
                "total": int(item.total or 0),
                "is_component": bool(getattr(item, "is_component", False)),
                "note": getattr(item, "note", "") or "",
            }
            for item in active_items
        ],
    }


def _table_payload(table: Table, orders: list[dict], now) -> dict:
    if orders:
        statuses = {o["status"] for o in orders}
        if statuses <= {"served"}:
            effective_status = "seated"
        else:
            effective_status = "occupied"
    else:
        effective_status = table.status or "free"

    primary = orders[0] if orders else None
    total_active = sum(int(o["total"] or 0) for o in orders)
    items_active = sum(int(o["items_count"] or 0) for o in orders)
    return {
        "id": str(table.id),
        "name": table.name,
        "capacity": int(table.capacity or 0),
        "status": table.status or "free",
        "effective_status": effective_status,
        "floor_id": str(table.floor_id) if table.floor_id else None,
        "floor_name": table.floor.name if table.floor else "Main / Unassigned",
        "x": table.x,
        "y": table.y,
        "active_orders": orders,
        "active_order": primary,
        "active_total": total_active,
        "active_items_count": items_active,
    }


class DineInOverviewView(APIView):
    """Live table + active dine-in order overview."""
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def get(self, request):
        company = request.user.company
        now = timezone.now()

        tables = list(
            Table.objects.filter(company=company)
            .select_related("floor")
            .order_by("floor__name", "name")
        )
        active_orders = list(
            Order.objects.filter(company=company, order_type=DINE_IN_TYPE)
            .exclude(status__in=CLOSED_STATUSES)
            .prefetch_related("items")
            .order_by("created_at")
        )

        by_table: dict[str, list[dict]] = defaultdict(list)
        unassigned_orders: list[dict] = []
        for order in active_orders:
            summary_item = _order_summary(order, now)
            tid = summary_item["table_id"]
            if tid:
                by_table[tid].append(summary_item)
            else:
                unassigned_orders.append(summary_item)

        table_payloads = [
            _table_payload(table, by_table.get(str(table.id), []), now)
            for table in tables
        ]

        table_orders_flat = [o for table_orders in by_table.values() for o in table_orders]

        summary = {
            "total_tables": len(table_payloads),
            "free": sum(1 for t in table_payloads if t["effective_status"] == "free"),
            "occupied": sum(1 for t in table_payloads if t["effective_status"] == "occupied"),
            "seated": sum(1 for t in table_payloads if t["effective_status"] == "seated"),
            "reserved": sum(1 for t in table_payloads if t["effective_status"] == "reserved"),
            "cleaning": sum(1 for t in table_payloads if t["effective_status"] == "cleaning"),
            "active_orders": len(active_orders),
            "active_orders_total": (
                sum(int(o["total"] or 0) for o in table_orders_flat)
                + sum(int(o["total"] or 0) for o in unassigned_orders)
            ),
            "active_items": (
                sum(int(o["items_count"] or 0) for o in table_orders_flat)
                + sum(int(o["items_count"] or 0) for o in unassigned_orders)
            ),
        }

        floor_map: dict[str, dict] = {}
        for t in table_payloads:
            fid = t["floor_id"] or "unassigned"
            if fid not in floor_map:
                floor_map[fid] = {
                    "id": fid,
                    "name": t["floor_name"],
                    "tables": [],
                }
            floor_map[fid]["tables"].append(t)

        return Response({
            "tables": table_payloads,
            "floors": list(floor_map.values()),
            "unassigned_orders": unassigned_orders,
            "summary": summary,
            "generated_at": now.isoformat(),
        })


class TableStatusView(APIView):
    """Change a table's status (free / cleaning / reserved / occupied / seated)."""
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]

    ALLOWED = {"free", "cleaning", "reserved", "occupied", "seated"}

    def post(self, request, table_id):
        company = request.user.company
        table = Table.objects.filter(id=table_id, company=company).first()
        if not table:
            return Response({"detail": "Table not found."}, status=status.HTTP_404_NOT_FOUND)

        new_status = str(request.data.get("status") or "").strip().lower()
        if new_status not in self.ALLOWED:
            return Response(
                {"detail": "Status must be one of free, cleaning, reserved, occupied, seated."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        has_active = (
            Order.objects.filter(company=company, table_id=table.id, order_type=DINE_IN_TYPE)
            .exclude(status__in=CLOSED_STATUSES)
            .exists()
        )
        if has_active and new_status in {"free", "cleaning", "reserved"}:
            return Response(
                {"detail": "Table has an active order. Checkout or move the order first."},
                status=status.HTTP_409_CONFLICT,
            )

        table.status = new_status
        table.save(update_fields=["status"])

        try:
            AuditEvent.objects.create(
                company=company,
                actor=request.user,
                action="table.status_changed",
                entity_type="Table",
                entity_id=str(table.id),
                summary=f"Table {table.name} marked {new_status}",
            )
        except Exception:
            pass

        now = timezone.now()
        orders = [
            _order_summary(o, now)
            for o in Order.objects.filter(
                company=company, table_id=table.id, order_type=DINE_IN_TYPE
            )
            .exclude(status__in=CLOSED_STATUSES)
            .prefetch_related("items")
        ]
        return Response(_table_payload(table, orders, now))


class MoveOrderTableView(APIView):
    """Move an active dine-in order to another table."""
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]

    def post(self, request, order_id):
        company = request.user.company
        order = (
            Order.objects.filter(id=order_id, company=company)
            .prefetch_related("items")
            .first()
        )
        if not order:
            return Response({"detail": "Order not found."}, status=status.HTTP_404_NOT_FOUND)
        if order.status in CLOSED_STATUSES:
            return Response(
                {"detail": "This order is already closed."},
                status=status.HTTP_409_CONFLICT,
            )

        target_id = request.data.get("tableId")
        if not target_id:
            return Response(
                {"detail": "tableId is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        target = Table.objects.filter(id=target_id, company=company).first()
        if not target:
            return Response(
                {"detail": "Target table not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        old_table_id = order.table_id
        if old_table_id and str(old_table_id) == str(target.id):
            return Response(
                {"detail": "Order is already on this table."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        target_has_active = (
            Order.objects.filter(company=company, table_id=target.id, order_type=DINE_IN_TYPE)
            .exclude(status__in=CLOSED_STATUSES)
            .exclude(pk=order.pk)
            .exists()
        )
        if target_has_active:
            return Response(
                {"detail": "Target table already has an active order. Close or move it first."},
                status=status.HTTP_409_CONFLICT,
            )

        with transaction.atomic():
            old_table = (
                Table.objects.filter(id=old_table_id, company=company).first()
                if old_table_id
                else None
            )
            order.table_id = target.id
            update_fields = ["table_id", "updated_at"]
            if hasattr(order, "table_name"):
                order.table_name = target.name
                update_fields.append("table_name")
            order.save(update_fields=update_fields)

            target.status = "occupied"
            target.save(update_fields=["status"])

            if old_table:
                old_still_active = (
                    Order.objects.filter(
                        company=company, table_id=old_table.id, order_type=DINE_IN_TYPE
                    )
                    .exclude(status__in=CLOSED_STATUSES)
                    .exclude(pk=order.pk)
                    .exists()
                )
                if not old_still_active and old_table.status in ("occupied", "seated"):
                    old_table.status = "free"
                    old_table.save(update_fields=["status"])

            try:
                AuditEvent.objects.create(
                    company=company,
                    actor=request.user,
                    action="order.table_moved",
                    entity_type="Order",
                    entity_id=str(order.id),
                    summary=f"Order {order.order_no} moved to {target.name}",
                )
            except Exception:
                pass

        now = timezone.now()
        order_summary = _order_summary(order, now)
        return Response({
            "detail": f"Order moved to {target.name}.",
            "order": order_summary,
            "table": _table_payload(target, [order_summary], now),
            "old_table_id": str(old_table_id) if old_table_id else None,
        })