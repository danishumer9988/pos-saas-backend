from __future__ import annotations

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.accounts.permissions import HasModulePermission
from apps.catalog.models import Product, Deal
from apps.inventory.models import StockMovement
from apps.ops.models import CompanySettings
from apps.parties.models import Customer

from .models import (
    Payment, Sale, SaleLine, SaleReturn, ReturnLine,
    Order, OrderItem, OrderStatusHistory, KitchenTicket, KitchenTicketItem,
)
from .serializers import (
    SaleSerializer,
    SaleReturnSerializer,
    OrderSerializer,
    KitchenTicketSerializer,
)

ORDER_TYPES = {"dine_in", "takeaway", "delivery"}
ACTIVE_PREPARE_STATUSES = ("new", "preparing", "ready")


def _next_customer_code(company) -> str:
    last = (
        Customer.objects.filter(company=company, code__startswith="CUS-")
        .order_by("-code")
        .first()
    )
    n = 1
    if last and getattr(last, "code", None):
        try:
            n = int(str(last.code).split("-")[-1]) + 1
        except Exception:
            n = Customer.objects.filter(company=company).count() + 1
    while Customer.objects.filter(company=company, code=f"CUS-{n:04d}").exists():
        n += 1
    return f"CUS-{n:04d}"


def _resolve_customer(company, customer_id=None, customer_name="", customer_phone=""):
    cust = None
    if customer_id:
        cust = Customer.objects.filter(id=customer_id, company=company).first()

    phone = (customer_phone or "").strip()
    name = (customer_name or "").strip()

    if cust is None and phone:
        cust = Customer.objects.filter(company=company, phone=phone).first()

    if cust is None and name and name.lower() not in ("walk-in", "walk-in customer", "walkin", "walkin customer"):
        cust = Customer.objects.filter(company=company, name__iexact=name).first()
        if cust is None:
            create_kwargs = {"company": company, "name": name, "phone": phone}
            for fld, val in (("code", _next_customer_code(company)), ("is_active", True), ("status", "active")):
                try:
                    Customer._meta.get_field(fld)
                    create_kwargs[fld] = val
                except Exception:
                    pass
            cust = Customer.objects.create(**create_kwargs)

    if cust is not None:
        changed = []
        if name and (not cust.name or cust.name.lower() in ("walk-in", "walk-in customer")):
            cust.name = name
            changed.append("name")
        if phone and not getattr(cust, "phone", ""):
            cust.phone = phone
            changed.append("phone")
        if changed:
            cust.save(update_fields=changed)

    return cust


def _bump_customer_stats(cust: Customer, total: int, paid: int):
    if cust is None:
        return
    locked = Customer.objects.select_for_update().filter(pk=cust.pk).first()
    if not locked:
        return
    locked.total_purchases = int(getattr(locked, "total_purchases", 0) or 0) + int(total or 0)
    locked.purchase_count = int(getattr(locked, "purchase_count", 0) or 0) + 1
    locked.last_purchase_at = timezone.now()
    due = max(int(total or 0) - int(paid or 0), 0)
    if due > 0:
        locked.outstanding = int(getattr(locked, "outstanding", 0) or 0) + due
    for fld in ("total_paid", "paid"):
        if hasattr(locked, fld):
            setattr(locked, fld, int(getattr(locked, fld) or 0) + int(paid or 0))
            break
    locked.save()


def next_invoice_no(company) -> str:
    with transaction.atomic():
        settings, _ = CompanySettings.objects.select_for_update().get_or_create(company=company)
        data = settings.data or {}
        pos = data.get("pos") or {}
        prefix = pos.get("invoicePrefix", data.get("invoice_prefix", "INV-"))
        counter = int(pos.get("nextInvoiceNumber", data.get("next_invoice_number", 1)))
        while Sale.objects.filter(company=company, invoice_no=f"{prefix}{counter:06d}").exists():
            counter += 1
        pos["nextInvoiceNumber"] = counter + 1
        data["pos"] = pos
        settings.data = data
        settings.save(update_fields=["data"])
    return f"{prefix}{counter:06d}"


def next_order_no(company) -> str:
    import secrets
    while True:
        candidate = f"ORD-{timezone.now():%Y%m%d}-{secrets.token_hex(3).upper()}"
        if not Order.objects.filter(company=company, order_no=candidate).exists():
            return candidate


def _round_half_up(value: float) -> int:
    return int(value + 0.5) if value >= 0 else -int(-value + 0.5)


def _validated_unit_price(product, item_data):
    raw_price = item_data.get("unitPrice")
    price = int(product.sale_price if raw_price is None else raw_price)
    expected = int(product.sale_price)
    variants = product.variants or []
    item_sku = item_data.get("sku")
    if product.has_variants and variants:
        selected = next((v for v in variants if item_sku and v.get("sku") == item_sku), None)
        if selected is None and item_sku == product.sku and variants:
            selected = variants[0]
        if selected is None:
            raise ValidationError({"sku": f"Select a valid variant for {product.name}."})
        expected = int(selected.get("price", product.sale_price))
    if price != expected:
        raise ValidationError({"unitPrice": f"The current price for {product.name} is {expected}. Refresh the product and try again."})
    return price


def _deduct_stock(company, product, qty, reference, user_name, variant_sku=None):
    if product is None or product.is_ongoing:
        return
    if qty <= 0:
        raise ValidationError({"quantity": "Quantity must be greater than zero."})
    if product.has_variants and product.variants:
        variants = list(product.variants)
        variant = next((v for v in variants if variant_sku and v.get("sku") == variant_sku), None)
        if variant is None and variant_sku == product.sku and variants:
            variant = variants[0]
        if variant is None:
            raise ValidationError({"sku": f"A valid stock variant is required for {product.name}."})
        variant_stock = int(variant.get("stock", 0))
        if variant_stock < qty:
            raise ValidationError({"stock": f"Insufficient stock for {product.name} ({variant.get('label', variant_sku)}). Available: {variant_stock}, requested: {qty}."})
        variant["stock"] = variant_stock - qty
        product.variants = variants
        product.stock = sum(int(v.get("stock", 0)) for v in variants)
    else:
        if product.stock < qty:
            raise ValidationError({"stock": f"Insufficient stock for {product.name}. Available: {product.stock}, requested: {qty}."})
        product.stock -= qty
    product.save(update_fields=["stock", "variants", "updated_at"])
    StockMovement.objects.create(
        company=company, product=product, type="sale",
        quantity=-qty, balance_after=product.stock,
        reference=reference, user_name=user_name,
    )


def _restore_stock(company, product, qty, reference, user_name, reason="cancelled", variant_sku=None):
    """Restore stock that was previously deducted for an order.

    These are stock corrections triggered by order edits / cancellations — NOT
    customer sales returns. Log them as type="adjustment" with a specific
    reason (order_cancelled / order_modified / order_removed) so they do not
    show up under "Return" in Stock Movements (which is reserved for genuine
    SaleReturn records).
    """
    if product is None or product.is_ongoing:
        return
    if product.has_variants and product.variants:
        variants = list(product.variants)
        variant = next((v for v in variants if variant_sku and v.get("sku") == variant_sku), None)
        if variant is None and variant_sku == product.sku and variants:
            variant = variants[0]
        if variant is None:
            raise ValidationError({"sku": f"A valid stock variant is required to restore {product.name}."})
        variant["stock"] = int(variant.get("stock", 0)) + qty
        product.variants = variants
        product.stock = sum(int(v.get("stock", 0)) for v in variants)
    else:
        product.stock += qty
    product.save(update_fields=["stock", "variants", "updated_at"])
    StockMovement.objects.create(
        company=company, product=product,
        type="adjustment",
        quantity=qty, balance_after=product.stock,
        reference=reference,
        reason=f"order_{reason}",
        note=f"Order {reason}",
        user_name=user_name,
    )


def _create_order_item(order, item_data, company):
    deal_id = item_data.get("dealId")
    override = item_data.get("sendToKitchen")

    if deal_id:
        try:
            deal = Deal.objects.get(id=deal_id, company=company)
        except Deal.DoesNotExist:
            raise ValueError("Deal not found.")
        client_price = int(item_data.get("unitPrice", 0))
        if client_price != deal.price:
            raise ValueError(f"Deal price mismatch (client={client_price}, server={deal.price}).")
        qty = int(item_data.get("quantity", 1))
        if qty <= 0:
            raise ValueError("Deal quantity must be greater than zero.")

        comps = list(deal.components.select_related("product__category").all())
        if override is not None:
            send_to_kitchen = bool(override)
        else:
            if comps:
                send_to_kitchen = any(
                    getattr(getattr(comp.product, "category", None), "station", "kitchen") == "kitchen"
                    for comp in comps
                )
            else:
                send_to_kitchen = True

        parent = OrderItem.objects.create(
            order=order, deal=deal,
            name=f"[DEAL] {deal.name}", sku=f"DEAL-{str(deal.id)[:8]}",
            unit_price=deal.price, quantity=qty,
            discount=0, tax_rate=0, tax_amount=0,
            total=deal.price * qty, is_component=False,
            send_to_kitchen=send_to_kitchen,
        )
        for comp in comps:
            product = Product.objects.select_for_update().get(id=comp.product_id, company=company)
            OrderItem.objects.create(
                order=order, product=product, deal=deal, parent_item=parent,
                name=f"{product.name} ({comp.variant_label})" if comp.variant_label else product.name,
                sku=comp.variant_sku or product.sku,
                unit_price=0, quantity=comp.quantity * qty,
                discount=0, tax_rate=float(product.tax_rate), tax_amount=0,
                total=0, is_component=True,
                send_to_kitchen=send_to_kitchen,
            )
        return parent

    product_id = item_data.get("productId")
    if not product_id:
        raise ValueError("Order item missing product and deal.")
    product = Product.objects.select_for_update().select_related("category").get(id=product_id, company=company)
    quantity = int(item_data.get("quantity", 1))
    if quantity <= 0:
        raise ValueError("Quantity must be positive.")
    unit_price = _validated_unit_price(product, item_data)
    discount = int(item_data.get("discount") or 0)
    if unit_price < 0 or discount < 0 or discount > unit_price * quantity:
        raise ValueError(f"Invalid price or discount for {product.name}.")
    gross = unit_price * quantity
    net = gross - discount
    tax_rate = float(product.tax_rate)
    tax_amount = _round_half_up(net * tax_rate / 100)

    if override is not None:
        send_to_kitchen = bool(override)
    else:
        send_to_kitchen = getattr(getattr(product, "category", None), "station", "kitchen") == "kitchen"

    return OrderItem.objects.create(
        order=order, product=product,
        name=product.name, sku=item_data.get("sku") or product.sku,
        unit_price=unit_price, quantity=quantity, discount=discount,
        tax_rate=tax_rate, tax_amount=tax_amount,
        total=net + tax_amount,
        modifiers=item_data.get("modifiers") or [],
        note=item_data.get("note") or "",
        is_component=False,
        send_to_kitchen=send_to_kitchen,
    )


def _create_kitchen_ticket(order, ticket_type, user_name, items=None):
    if items is None:
        source = list(
            order.items.filter(is_removed=False, is_component=False, send_to_kitchen=True)
        )
    else:
        source = [
            i for i in items
            if getattr(i, "send_to_kitchen", True)
            and not getattr(i, "is_component", False)
            and not getattr(i, "is_removed", False)
        ]

    if not source:
        return None

    existing = KitchenTicket.objects.filter(order=order).count()
    ticket_no = f"KT-{order.order_no}-{existing + 1:02d}"
    ticket = KitchenTicket.objects.create(
        company=order.company, order=order, ticket_no=ticket_no,
        ticket_type=ticket_type, status='new', created_by=user_name,
    )
    for item in source:
        KitchenTicketItem.objects.create(
            ticket=ticket, order_item=item,
            name=item.name, sku=item.sku, quantity=item.quantity,
            modifiers=item.modifiers, note=item.note,
        )
    return ticket


def _recalculate_order(order, order_level_discount: int = 0):
    billable = order.items.filter(is_removed=False, is_component=False)
    subtotal = sum(int(i.unit_price or 0) * int(i.quantity or 0) for i in billable)
    line_discount_total = sum(int(i.discount or 0) for i in billable)
    tax_total = sum(int(i.tax_amount or 0) for i in billable)
    items_total = sum(int(i.total or 0) for i in billable)
    order.subtotal = subtotal
    order.discount = line_discount_total + int(order_level_discount or 0)
    order.tax = tax_total
    order.total = max(0, items_total - int(order_level_discount or 0))


class SaleViewSet(viewsets.ModelViewSet):
    permission_module = "sales"
    permission_create_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = SaleSerializer
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        qs = Sale.objects.filter(company=self.request.user.company).prefetch_related("lines", "payments").order_by("-created_at")
        customer_id = self.request.query_params.get("customerId")
        if customer_id:
            qs = qs.filter(customer_id=customer_id)
        return qs

    def create(self, request, *args, **kwargs):
        data = request.data
        if not request.user.company.is_verified or request.user.company.subscription_status != "active":
            return Response({"detail": "This company is not yet verified or its subscription is not active. Contact the platform administrator."}, status=403)
        lines_in = data.get("lines") or []
        payments_in = data.get("payments") or []
        if not lines_in:
            return Response({"detail": "Add at least one item."}, status=422)

        order_ids_raw = data.get("orderIds") or []
        if isinstance(order_ids_raw, str):
            order_ids_raw = [x.strip() for x in order_ids_raw.split(",") if x.strip()]
        primary_order_id = data.get("orderId")
        if primary_order_id and str(primary_order_id) not in [str(x) for x in order_ids_raw]:
            order_ids_raw = [primary_order_id, *order_ids_raw]

        linked_orders = []
        linked_order = None
        if order_ids_raw:
            unique_ids = []
            for oid in order_ids_raw:
                if str(oid) not in [str(u) for u in unique_ids]:
                    unique_ids.append(oid)
            linked_orders = list(Order.objects.filter(id__in=unique_ids, company=request.user.company))
            if len(linked_orders) != len(unique_ids):
                return Response({"detail": "One or more orders do not belong to this company or no longer exist."}, status=400)
            for lo in linked_orders:
                if not lo.stock_deducted:
                    return Response({"detail": "This order has no reserved stock. Refresh the order before checkout."}, status=409)
                if lo.status in ("completed", "cancelled"):
                    return Response({"detail": "This order is already closed."}, status=409)
            linked_order = linked_orders[0]

        counter = None
        counter_id = data.get("counterId") or request.headers.get("X-POS-Counter-ID")
        if counter_id:
            from apps.ops.models import POSCounter, CashierAssignment
            counter = POSCounter.objects.filter(id=counter_id, company=request.user.company, status="active", location__is_active=True).first()
            if counter is None:
                return Response({"detail": "Invalid or inactive POS counter."}, status=400)
            assigned = CashierAssignment.objects.filter(company=request.user.company, cashier=request.user, counter=counter, is_active=True, starts_at__lte=timezone.now()).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now())).exists()
            if not assigned and request.user.role not in ("owner", "admin", "manager") and not request.user.is_superuser:
                return Response({"detail": "You are not authorized to use this POS counter."}, status=403)

        with transaction.atomic():
            resolved_customer = _resolve_customer(
                request.user.company,
                data.get("customerId"),
                data.get("customerName") or "",
                data.get("customerPhone") or "",
            )

            subtotal = 0
            line_discount = 0
            tax_total = 0
            sale = Sale.objects.create(
                company=request.user.company, counter=counter, invoice_no=next_invoice_no(request.user.company),
                order=linked_order,
                customer=resolved_customer,
                customer_id=resolved_customer.id if resolved_customer else None,
                customer_name=(
                    resolved_customer.name if resolved_customer
                    else (data.get("customerName") or "Walk-in Customer")
                ),
                customer_phone=(
                    getattr(resolved_customer, "phone", "") if resolved_customer
                    else (data.get("customerPhone") or "")
                ),
                cashier=request.user, cashier_name=request.user.full_name,
                order_type=data.get("orderType") or "dine_in", note=data.get("note") or "",
            )
            for line in lines_in:
                product_id = line.get("productId")
                quantity = int(line.get("quantity") or 0)
                if quantity <= 0:
                    raise ValidationError({"lines": "Every sale line must have a quantity greater than zero."})
                if product_id:
                    product = Product.objects.select_for_update().get(id=product_id, company=request.user.company)
                    unit_price = _validated_unit_price(product, line)
                    discount = int(line.get("discount") or 0)
                    if unit_price < 0 or discount < 0 or discount > unit_price * quantity:
                        raise ValidationError({"lines": f"Invalid price or discount for {product.name}."})
                    gross = unit_price * quantity
                    net = gross - discount
                    tax_rate = float(product.tax_rate)
                    tax_amount = _round_half_up(net * tax_rate / 100)
                    SaleLine.objects.create(
                        sale=sale, product=product, name=product.name, sku=line.get("sku") or product.sku,
                        unit_price=unit_price, quantity=quantity, discount=discount,
                        tax_rate=tax_rate, tax_amount=tax_amount, total=net + tax_amount,
                    )
                    if not linked_orders:
                        _deduct_stock(request.user.company, product, quantity, sale.invoice_no, request.user.full_name, line.get("sku") or product.sku)
                else:
                    deal_id = line.get("dealId")
                    if deal_id:
                        try:
                            deal = Deal.objects.get(id=deal_id, company=request.user.company)
                        except Deal.DoesNotExist:
                            raise ValidationError({"lines": "Deal does not belong to this company."})
                        unit_price = int(line.get("unitPrice") or 0)
                        if unit_price != deal.price:
                            raise ValidationError({"lines": f"The price for deal {deal.name} must be {deal.price}."})
                    else:
                        unit_price = int(line.get("unitPrice") or 0)
                    discount = int(line.get("discount") or 0)
                    gross = unit_price * quantity
                    net = gross - discount
                    tax_rate = float(line.get("taxRate") or 0)
                    tax_amount = _round_half_up(net * tax_rate / 100)
                    SaleLine.objects.create(
                        sale=sale, product=None, name=line.get("name") or "Deal", sku=line.get("sku") or "",
                        unit_price=unit_price, quantity=quantity, discount=discount,
                        tax_rate=tax_rate, tax_amount=tax_amount, total=net + tax_amount,
                    )
                    if deal_id and not linked_orders:
                        for component in deal.components.select_related("product").all():
                            component_product = Product.objects.select_for_update().get(id=component.product_id, company=request.user.company)
                            _deduct_stock(
                                request.user.company, component_product, component.quantity * quantity,
                                sale.invoice_no, request.user.full_name,
                                component.variant_sku or component_product.sku,
                            )
                subtotal += gross
                line_discount += discount
                tax_total += tax_amount

            order_discount = int(data.get("discount") or 0)
            if order_discount < 0 or order_discount > subtotal - line_discount:
                raise ValidationError({"discount": "Order discount exceeds the remaining subtotal."})
            total = subtotal - line_discount - order_discount + tax_total
            if linked_orders:
                combined_total = sum(int(o.total or 0) for o in linked_orders)
                if total != combined_total:
                    raise ValidationError({"total": "Checkout total does not match the saved order(s). Reopen the order and refresh its items before payment."})
            paid = 0
            change = 0
            allowed_methods = {"cash", "card", "bank", "jazzcash", "easypaisa", "credit", "other"}
            for p in payments_in:
                amount = int(p.get("amount") or 0)
                received = int(p.get("received") if p.get("received") is not None else amount)
                ch = int(p.get("change") or 0)
                method = str(p.get("method") or "cash").lower()
                if method not in allowed_methods:
                    raise ValidationError({"payments": f"Unsupported payment method: {method}."})
                if amount < 0 or received < 0 or ch < 0:
                    raise ValidationError({"payments": "Payment amounts, received amounts and change cannot be negative."})
                if method == "credit" and (received or ch):
                    raise ValidationError({"payments": "Credit payments cannot have received cash or change."})
                if method == "cash" and received < amount:
                    raise ValidationError({"payments": "Cash received cannot be less than the payment amount."})
                if method == "cash" and ch != received - amount:
                    raise ValidationError({"payments": "Cash change does not match received minus payment amount."})
                Payment.objects.create(sale=sale, method=method, amount=amount, received=received, change=ch)
                if method != "credit":
                    paid += amount
                change += ch
            if paid > total:
                raise ValidationError({"payments": "Payments exceed the sale total."})
            if total > 0 and not payments_in:
                raise ValidationError({"payments": "Add at least one payment or credit entry."})

            if resolved_customer is not None:
                _bump_customer_stats(resolved_customer, total, paid)

            sale.subtotal = subtotal
            sale.discount = line_discount + order_discount
            sale.tax = tax_total
            sale.total = total
            sale.paid = paid
            sale.due = max(total - paid, 0)
            sale.change = change
            if sale.due == 0:
                sale.status = "paid"
            elif paid > 0:
                sale.status = "partial"
            else:
                sale.status = "credit"
            sale.save()

            if linked_orders:
                for lo in linked_orders:
                    lo.status = "completed"
                    lo.save(update_fields=["status", "updated_at"])
                    OrderStatusHistory.objects.create(
                        order=lo,
                        status="completed",
                        changed_by=request.user.full_name,
                        note=f"Checked out as {sale.invoice_no}",
                    )
        return Response(SaleSerializer(sale).data, status=201)


class ReturnViewSet(viewsets.ModelViewSet):
    permission_module = "sales"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = SaleReturnSerializer
    http_method_names = ["get", "head", "options"]

    def get_queryset(self):
        return SaleReturn.objects.filter(company=self.request.user.company).order_by("-created_at")


class OrderViewSet(viewsets.ModelViewSet):
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = OrderSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Order.objects.filter(company=self.request.user.company).prefetch_related("items__components").order_by("-created_at")
        status_filter = self.request.query_params.get("status")
        if status_filter and status_filter != "all":
            if status_filter == "active":
                qs = qs.exclude(status__in=["completed", "cancelled"])
            else:
                qs = qs.filter(status=status_filter)
        return qs

    def create(self, request, *args, **kwargs):
        data = request.data
        if not request.user.company.is_verified or request.user.company.subscription_status != "active":
            return Response({"detail": "This company is not yet verified or its subscription is not active. Contact the platform administrator."}, status=403)

        order_type = str(data.get("orderType") or "dine_in").strip().lower()
        if order_type not in ORDER_TYPES:
            return Response({"detail": "Invalid order type."}, status=400)

        counter = None
        counter_id = data.get("counterId") or request.headers.get("X-POS-Counter-ID")
        if counter_id:
            from apps.ops.models import POSCounter, CashierAssignment
            counter = POSCounter.objects.filter(id=counter_id, company=request.user.company, status="active", location__is_active=True).first()
            if counter is None:
                return Response({"detail": "Invalid or inactive POS counter."}, status=400)
            assigned = CashierAssignment.objects.filter(company=request.user.company, cashier=request.user, counter=counter, is_active=True, starts_at__lte=timezone.now()).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now())).exists()
            if not assigned and request.user.role not in ("owner", "admin", "manager") and not request.user.is_superuser:
                return Response({"detail": "You are not authorized to use this POS counter."}, status=403)

        items_in = data.get("items") or []
        if not items_in:
            return Response({"detail": "Add at least one item."}, status=422)
        if not request.user or not request.user.id:
            return Response({"detail": "Authenticated user required."}, status=401)

        table_id = data.get("tableId") if order_type == "dine_in" else None
        table_name = (data.get("tableName") or "") if order_type == "dine_in" else ""
        if table_id:
            from apps.ops.models import Table
            if not Table.objects.filter(id=table_id, company=request.user.company).exists():
                return Response({"detail": "Table does not belong to this company."}, status=400)

        try:
            with transaction.atomic():
                resolved_customer = _resolve_customer(
                    request.user.company,
                    data.get("customerId"),
                    data.get("customerName") or "",
                    data.get("customerPhone") or "",
                )

                existing_active = None
                if order_type == "dine_in" and table_id:
                    existing_active = (
                        Order.objects.select_for_update()
                        .filter(
                            company=request.user.company,
                            table_id=table_id,
                            order_type="dine_in",
                            status__in=ACTIVE_PREPARE_STATUSES,
                        )
                        .order_by("-created_at")
                        .first()
                    )

                inherited_customer = resolved_customer
                inherited_customer_name = data.get("customerName") or (inherited_customer.name if inherited_customer else "")
                inherited_customer_phone = data.get("customerPhone") or (getattr(inherited_customer, "phone", "") if inherited_customer else "")
                if order_type == "dine_in" and table_id and inherited_customer is None and not inherited_customer_name:
                    prev = (
                        Order.objects.filter(company=request.user.company, table_id=table_id, order_type="dine_in")
                        .exclude(status="cancelled")
                        .order_by("-created_at")
                        .first()
                    )
                    if prev:
                        inherited_customer = prev.customer
                        inherited_customer_name = prev.customer_name
                        inherited_customer_phone = prev.customer_phone

                if existing_active is not None:
                    old_billable = list(existing_active.items.filter(is_removed=False, is_component=False))
                    old_line_discount_total = sum(int(i.discount or 0) for i in old_billable)
                    existing_order_level_discount = max(0, int(existing_active.discount or 0) - old_line_discount_total)
                    new_order_level_discount = int(data.get("discount") or 0)
                    total_order_level_discount = existing_order_level_discount + new_order_level_discount

                    new_items = []
                    for item_data in items_in:
                        new_items.append(_create_order_item(existing_active, item_data, request.user.company))

                    kitchen_new = [ni for ni in new_items if getattr(ni, "send_to_kitchen", True) and not ni.is_component]

                    if existing_active.stock_deducted:
                        for ni in new_items:
                            if ni.product:
                                _deduct_stock(request.user.company, ni.product, ni.quantity, existing_active.order_no, request.user.full_name, ni.sku)
                    else:
                        for active_item in existing_active.items.filter(is_removed=False):
                            if active_item.product:
                                _deduct_stock(request.user.company, active_item.product, active_item.quantity, existing_active.order_no, request.user.full_name, active_item.sku)
                        existing_active.stock_deducted = True

                    if inherited_customer and existing_active.customer_id is None:
                        existing_active.customer = inherited_customer
                        existing_active.customer_id = inherited_customer.id
                    if not existing_active.customer_name and inherited_customer_name:
                        existing_active.customer_name = inherited_customer_name
                    if not existing_active.customer_phone and inherited_customer_phone:
                        existing_active.customer_phone = inherited_customer_phone
                    if counter and existing_active.counter_id is None:
                        existing_active.counter = counter
                    if data.get("note"):
                        existing_active.note = (existing_active.note + "\n" if existing_active.note else "") + str(data.get("note"))

                    existing_active.status = "preparing"
                    _recalculate_order(existing_active, total_order_level_discount)
                    existing_active.save()
                    if kitchen_new:
                        _create_kitchen_ticket(existing_active, "addition", request.user.full_name, items=kitchen_new)
                    OrderStatusHistory.objects.create(order=existing_active, status="preparing", changed_by=request.user.full_name, note="Items added from POS (same table)")
                    return Response(OrderSerializer(existing_active).data, status=201)

                order = Order.objects.create(
                    company=request.user.company,
                    counter=counter,
                    order_no=next_order_no(request.user.company),
                    status="preparing",
                    order_type=order_type,
                    table_id=table_id,
                    table_name=table_name,
                    customer=inherited_customer,
                    customer_id=inherited_customer.id if inherited_customer else None,
                    customer_name=inherited_customer_name or "",
                    customer_phone=inherited_customer_phone or "",
                    discount=data.get("discount", 0),
                    note=data.get("note", ""),
                )
                for item_data in items_in:
                    _create_order_item(order, item_data, request.user.company)

                for order_item in order.items.filter(is_removed=False):
                    if order_item.product:
                        _deduct_stock(request.user.company, order_item.product, order_item.quantity, order.order_no, request.user.full_name, order_item.sku)

                has_kitchen = order.items.filter(is_removed=False, is_component=False, send_to_kitchen=True).exists()
                order.stock_deducted = True
                order.status = "preparing" if has_kitchen else "served"
                _recalculate_order(order, int(data.get("discount") or 0))
                order.save()
                if has_kitchen:
                    _create_kitchen_ticket(order, "initial", request.user.full_name)
                OrderStatusHistory.objects.create(
                    order=order,
                    status=order.status,
                    changed_by=request.user.full_name,
                    note="Order sent to kitchen" if has_kitchen else "Order placed (direct items)",
                )
            return Response(OrderSerializer(order).data, status=201)
        except ValueError as e:
            return Response({"detail": str(e)}, status=400)
        except Product.DoesNotExist:
            return Response({"detail": "One of the products no longer exists."}, status=400)

    def update(self, request, *args, **kwargs):
        order = self.get_object()
        if order.status in ["completed", "cancelled"]:
            return Response({"detail": "Cannot modify a closed order."}, status=400)
        data = request.data
        items_in = data.get("items") or []
        new_items_for_ticket = []
        try:
            with transaction.atomic():
                old_table_id = order.table_id

                new_order_type = str(
                    data.get("orderType", data.get("order_type", order.order_type)) or order.order_type
                ).strip().lower()
                if new_order_type not in ORDER_TYPES:
                    raise ValidationError({"orderType": "Invalid order type."})

                new_status = data.get("status", order.status)
                if new_status not in {choice[0] for choice in Order.STATUS_CHOICES}:
                    raise ValidationError({"status": "Invalid order status."})
                if new_status == "served" and new_order_type != "dine_in":
                    new_status = "preparing"

                order.order_type = new_order_type
                order.status = new_status

                if "note" in data:
                    order.note = data.get("note") or ""

                resolved_customer = None
                if "customerId" in data or "customerName" in data or "customerPhone" in data:
                    resolved_customer = _resolve_customer(
                        request.user.company,
                        data.get("customerId", order.customer_id),
                        data.get("customerName", order.customer_name or ""),
                        data.get("customerPhone", order.customer_phone or ""),
                    )
                    order.customer = resolved_customer
                    if resolved_customer:
                        order.customer_id = resolved_customer.id
                        if "customerName" not in data or not order.customer_name:
                            order.customer_name = resolved_customer.name
                        if "customerPhone" not in data or not order.customer_phone:
                            order.customer_phone = getattr(resolved_customer, "phone", "") or ""
                    else:
                        if "customerName" in data:
                            order.customer_name = data.get("customerName") or ""
                        if "customerPhone" in data:
                            order.customer_phone = data.get("customerPhone") or ""

                if new_order_type != "dine_in":
                    order.table_id = None
                    order.table_name = ""
                else:
                    if "tableId" in data:
                        tid = data.get("tableId") or None
                        if tid:
                            from apps.ops.models import Table
                            if not Table.objects.filter(id=tid, company=request.user.company).exists():
                                raise ValidationError({"tableId": "Table does not belong to this company."})
                        order.table_id = tid
                    if "tableName" in data:
                        order.table_name = data.get("tableName") or ""

                items_changed = False
                order_level_discount = None

                if "items" in data:
                    if not items_in:
                        raise ValidationError({"items": "An order must contain at least one item."})

                    old_billable = list(order.items.filter(is_removed=False, is_component=False))
                    old_line_discount_total = sum(int(i.discount or 0) for i in old_billable)
                    if "discount" in data:
                        order_level_discount = int(data.get("discount") or 0)
                    else:
                        order_level_discount = max(0, int(order.discount or 0) - old_line_discount_total)

                    if all(not item_data.get("id") for item_data in items_in):
                        active_items = list(order.items.select_for_update().filter(is_removed=False))
                        old_sigs = [
                            (oi.name, oi.sku, int(oi.unit_price or 0), int(oi.quantity or 0), int(oi.discount or 0), oi.note or "")
                            for oi in active_items
                        ]
                        if order.stock_deducted:
                            for old_item in active_items:
                                if old_item.product:
                                    _restore_stock(request.user.company, old_item.product, old_item.quantity,
                                                   order.order_no, request.user.full_name, "modified", old_item.sku)
                        for old_item in active_items:
                            old_item.is_removed = True
                            old_item.removed_at = timezone.now()
                            old_item.save(update_fields=["is_removed", "removed_at"])

                        created_items = []
                        for item_data in items_in:
                            new_item = _create_order_item(order, item_data, request.user.company)
                            created_items.append(new_item)

                        if order.stock_deducted:
                            for active_item in order.items.select_for_update().filter(is_removed=False):
                                if active_item.product:
                                    _deduct_stock(request.user.company, active_item.product, active_item.quantity,
                                                  order.order_no, request.user.full_name, active_item.sku)

                        used_old = [False] * len(old_sigs)
                        for ci in created_items:
                            sig = (ci.name, ci.sku, int(ci.unit_price or 0), int(ci.quantity or 0), int(ci.discount or 0), ci.note or "")
                            matched = False
                            for idx, osig in enumerate(old_sigs):
                                if not used_old[idx] and osig == sig:
                                    used_old[idx] = True
                                    matched = True
                                    break
                            if not matched:
                                new_items_for_ticket.append(ci)
                        items_changed = bool(new_items_for_ticket) or any(not u for u in used_old)
                    else:
                        existing = {str(i.id): i for i in order.items.filter(is_removed=False, is_component=False)}
                        incoming_ids = set()
                        for item_data in items_in:
                            item_id = item_data.get("id")
                            if item_id and str(item_id) in existing:
                                incoming_ids.add(str(item_id))
                                ex = existing[str(item_id)]
                                new_qty = int(item_data.get("quantity", ex.quantity))
                                if new_qty <= 0:
                                    raise ValidationError({"quantity": "Quantity must be greater than zero."})
                                if new_qty != ex.quantity:
                                    items_changed = True
                                    if ex.product and order.stock_deducted:
                                        delta = new_qty - ex.quantity
                                        if delta > 0:
                                            _deduct_stock(request.user.company, ex.product, delta, order.order_no, request.user.full_name, ex.sku)
                                        else:
                                            _restore_stock(request.user.company, ex.product, -delta, order.order_no, request.user.full_name, "modified", ex.sku)
                                ex.quantity = new_qty
                                ex.discount = int(item_data.get("discount", ex.discount))
                                if ex.discount < 0 or ex.discount > ex.unit_price * ex.quantity:
                                    raise ValidationError({"discount": "Invalid item discount."})
                                net = (ex.unit_price * ex.quantity) - ex.discount
                                ex.tax_amount = _round_half_up(net * float(ex.tax_rate) / 100)
                                ex.total = net + ex.tax_amount
                                ex.note = item_data.get("note", ex.note)
                                ex.save()
                            else:
                                new_item = _create_order_item(order, item_data, request.user.company)
                                incoming_ids.add(str(new_item.id))
                                if new_item.product and order.stock_deducted:
                                    _deduct_stock(request.user.company, new_item.product, new_item.quantity, order.order_no, request.user.full_name, new_item.sku)
                                new_items_for_ticket.append(new_item)
                                items_changed = True
                        for item_id, ex in existing.items():
                            if item_id not in incoming_ids:
                                ex.is_removed = True
                                ex.removed_at = timezone.now()
                                ex.save(update_fields=["is_removed", "removed_at"])
                                items_changed = True
                                if ex.product and order.stock_deducted:
                                    _restore_stock(request.user.company, ex.product, ex.quantity, order.order_no, request.user.full_name, "removed", ex.sku)

                kitchen_new_items = [
                    ni for ni in new_items_for_ticket
                    if getattr(ni, "send_to_kitchen", True) and not getattr(ni, "is_component", False)
                ]

                if items_changed and order.status not in ("completed", "cancelled"):
                    if kitchen_new_items:
                        order.status = "preparing"

                if "items" in data or "discount" in data:
                    if order_level_discount is None:
                        if "discount" in data:
                            order_level_discount = int(data.get("discount") or 0)
                        else:
                            billable_now = list(order.items.filter(is_removed=False, is_component=False))
                            order_level_discount = max(0, int(order.discount or 0) - sum(int(i.discount or 0) for i in billable_now))
                    _recalculate_order(order, order_level_discount)

                order.save()

                if kitchen_new_items:
                    _create_kitchen_ticket(order, "addition", request.user.full_name, items=kitchen_new_items)

                if old_table_id and str(old_table_id) != str(order.table_id or ""):
                    from apps.ops.signals import sync_table_status
                    sync_table_status(order.company_id, old_table_id)
                if order.table_id:
                    from apps.ops.signals import sync_table_status
                    sync_table_status(order.company_id, order.table_id)
                if items_changed:
                    OrderStatusHistory.objects.create(order=order, status=order.status, changed_by=request.user.full_name, note="Order updated from POS")
            return Response(OrderSerializer(order).data)
        except ValueError as e:
            return Response({"detail": str(e)}, status=400)

    def partial_update(self, request, *args, **kwargs):
        order = self.get_object()
        data = request.data
        if any(k in data for k in ("items", "orderType", "order_type", "tableId", "tableName", "customerId", "customerName", "customerPhone", "discount")):
            return self.update(request, *args, **kwargs)

        if "status" in data:
            allowed = {choice[0] for choice in Order.STATUS_CHOICES}
            new_status = data["status"]
            if new_status not in allowed:
                raise ValidationError({"status": "Invalid order status."})
            if new_status == "served" and order.order_type != "dine_in":
                raise ValidationError({"status": "Only dine-in orders can be marked served."})
            if order.status in ("completed", "cancelled") and new_status != order.status:
                return Response({"detail": "A closed order cannot be reopened."}, status=400)
            if new_status != order.status:
                OrderStatusHistory.objects.create(order=order, status=new_status, changed_by=request.user.full_name, note="Status updated")
                order.status = new_status
                order.save(update_fields=["status", "updated_at"])
        return Response(OrderSerializer(order).data)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        order = self.get_object()
        if order.status in ['completed', 'cancelled']:
            return Response({"detail": "Order already closed."}, status=400)
        with transaction.atomic():
            order.status = 'cancelled'
            order.cancellation_reason = request.data.get("reason", "")
            order.cancelled_by = request.user.full_name
            order.cancelled_at = timezone.now()
            if order.stock_deducted:
                for item in order.items.filter(is_removed=False):
                    if item.product:
                        _restore_stock(request.user.company, item.product, item.quantity, order.order_no, request.user.full_name, "cancelled", item.sku)
                order.stock_deducted = False
            order.save()
            OrderStatusHistory.objects.create(order=order, status='cancelled', changed_by=request.user.full_name, note=order.cancellation_reason)
            _create_kitchen_ticket(order, 'cancellation', request.user.full_name)
        return Response(OrderSerializer(order).data)


class KitchenTicketViewSet(viewsets.ModelViewSet):
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = KitchenTicketSerializer
    pagination_class = None
    http_method_names = ['get', 'patch', 'head', 'options']

    def get_queryset(self):
        qs = KitchenTicket.objects.filter(company=self.request.user.company).select_related("order").prefetch_related("items").order_by("-created_at")
        order_id = self.request.query_params.get("orderId")
        if order_id:
            qs = qs.filter(order_id=order_id)
        return qs

    @action(detail=True, methods=['post'])
    def print(self, request, pk=None):
        ticket = self.get_object()
        ticket.printed_at = timezone.now()
        ticket.save(update_fields=["printed_at"])
        return Response(KitchenTicketSerializer(ticket).data)