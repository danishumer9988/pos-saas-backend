from __future__ import annotations
from apps.accounts.permissions import HasModulePermission
from django.db import transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from apps.catalog.models import Product, Deal
from apps.parties.models import Customer
from apps.ops.models import CompanySettings, RegisterSession
from apps.inventory.models import StockMovement
from .models import (
    Payment, Sale, SaleLine, SaleReturn, ReturnLine,
    Order, OrderItem, OrderStatusHistory, KitchenTicket, KitchenTicketItem,
)
from .serializers import SaleSerializer, SaleReturnSerializer, OrderSerializer, KitchenTicketSerializer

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
        company=company, product=product, type="return",
        quantity=qty, balance_after=product.stock,
        reference=reference, user_name=user_name,
        note=f"Order {reason}",
    )

def _create_order_item(order, item_data, company):
    deal_id = item_data.get("dealId")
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
        parent = OrderItem.objects.create(
            order=order, deal=deal,
            name=f"[DEAL] {deal.name}", sku=f"DEAL-{str(deal.id)[:8]}",
            unit_price=deal.price, quantity=qty,
            discount=0, tax_rate=0, tax_amount=0,
            total=deal.price * qty, is_component=False,
        )
        for comp in deal.components.all():
            product = Product.objects.select_for_update().get(id=comp.product_id, company=company)
            OrderItem.objects.create(
                order=order, product=product, deal=deal, parent_item=parent,
                name=f"{product.name} ({comp.variant_label})" if comp.variant_label else product.name,
                sku=comp.variant_sku or product.sku,
                unit_price=0, quantity=comp.quantity * qty,
                discount=0, tax_rate=float(product.tax_rate), tax_amount=0,
                total=0, is_component=True,
            )
        return parent
    else:
        product_id = item_data.get("productId")
        if not product_id:
            raise ValueError("Order item missing product and deal.")
        product = Product.objects.select_for_update().get(id=product_id, company=company)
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
        return OrderItem.objects.create(
            order=order, product=product,
            name=product.name, sku=item_data.get("sku") or product.sku,
            unit_price=unit_price, quantity=quantity, discount=discount,
            tax_rate=tax_rate, tax_amount=tax_amount,
            total=net + tax_amount,
            modifiers=item_data.get("modifiers") or [],
            note=item_data.get("note") or "",
            is_component=False,
        )

def _create_kitchen_ticket(order, ticket_type, user_name):
    existing = KitchenTicket.objects.filter(order=order).count()
    ticket_no = f"KT-{order.order_no}-{existing + 1:02d}"
    ticket = KitchenTicket.objects.create(
        company=order.company, order=order, ticket_no=ticket_no,
        ticket_type=ticket_type, status='new', created_by=user_name,
            )
    for item in order.items.filter(is_removed=False):
        KitchenTicketItem.objects.create(
            ticket=ticket, order_item=item,
            name=item.name, sku=item.sku, quantity=item.quantity,
            modifiers=item.modifiers, note=item.note,
        )
    return ticket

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

        if data.get("customerId") and not Customer.objects.filter(id=data["customerId"], company=request.user.company).exists():
            return Response({"detail": "Customer does not belong to this company."}, status=400)

        linked_order_id = data.get("orderId")
        linked_order = None
        if linked_order_id:
            try:
                linked_order = Order.objects.get(id=linked_order_id, company=request.user.company)
            except Order.DoesNotExist:
                return Response({"detail": "The order does not belong to this company or no longer exists."}, status=400)
            if not linked_order.stock_deducted:
                return Response({"detail": "This order has no reserved stock. Refresh the order before checkout."}, status=409)
            if linked_order.status in ("completed", "cancelled"):
                return Response({"detail": "This order is already closed."}, status=409)

        # until the POS client has completed device/counter selection.
        counter = None
        counter_id = data.get("counterId") or request.headers.get("X-POS-Counter-ID")
        from apps.ops.models import POSCounter, CashierAssignment
        if not counter_id and POSCounter.objects.filter(company=request.user.company, status="active", location__is_active=True).exists():
            raise ValidationError({"register": "Select your assigned POS counter and open its register before completing a sale."})
        if counter_id:
            
            from django.utils import timezone
            from django.db.models import Q
            counter = POSCounter.objects.filter(id=counter_id, company=request.user.company, status="active", location__is_active=True).first()
            if counter is None:
                return Response({"detail": "Invalid or inactive POS counter."}, status=400)
            assigned = CashierAssignment.objects.filter(company=request.user.company, cashier=request.user, counter=counter, is_active=True, starts_at__lte=timezone.now()).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=timezone.now())).exists()
            if not assigned and request.user.role not in ("owner", "admin", "manager") and not request.user.is_superuser:
                return Response({"detail": "You are not authorized to use this POS counter."}, status=403)

        with transaction.atomic():
            register_session = None
            if counter is not None:
                register_session = RegisterSession.objects.select_for_update().filter(
                    company=request.user.company, counter=counter, status="open",
                ).first()
                if register_session is None:
                    raise ValidationError({"register": "Open the cash register for this POS counter before completing a sale."})
                if register_session.cashier_id != request.user.id:
                    raise ValidationError({"register": "This register is currently assigned to another cashier. Complete a cashier handover before selling."})
            subtotal = 0
            line_discount = 0
            tax_total = 0
            sale = Sale.objects.create(
                company=request.user.company, counter=counter, invoice_no=next_invoice_no(request.user.company),
                order=linked_order,
                customer_id=data.get("customerId") or None,
                customer_name=data.get("customerName") or "Walk-in Customer",
                customer_phone=data.get("customerPhone") or "",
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
                    if linked_order is None:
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
                        sale=sale, product=None, deal=deal if deal_id else None,
                        name=line.get("name") or (deal.name if deal_id else "Deal"), sku=line.get("sku") or "",
                        unit_price=unit_price, quantity=quantity, discount=discount,
                        tax_rate=tax_rate, tax_amount=tax_amount, total=net + tax_amount,
                    )
                    if deal_id and linked_order is None:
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
            if linked_order is not None and total != linked_order.total:
                raise ValidationError({"total": "Checkout total does not match the saved order. Reopen the order and refresh its items before payment."})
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

            if data.get("customerId"):
                try:
                    cust = Customer.objects.select_for_update().get(id=data["customerId"], company=request.user.company)
                    cust.total_purchases += total
                    cust.purchase_count += 1
                    cust.last_purchase_at = timezone.now()
                    if total - paid > 0:
                        cust.outstanding += (total - paid)
                    cust.save()
                except Customer.DoesNotExist:
                    pass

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
            if register_session is not None:
                cash_total = sum(int(p.get("amount") or 0) for p in payments_in if str(p.get("method") or "").lower() == "cash")
                non_cash_total = sum(
                    int(p.get("amount") or 0) for p in payments_in
                    if str(p.get("method") or "").lower() not in ("cash", "credit")
                )
                register_session.cash_sales += cash_total
                register_session.card_sales += non_cash_total
                register_session.save(update_fields=["cash_sales", "card_sales"])
            if linked_order is not None:
                linked_order.status = "completed"
                linked_order.save(update_fields=["status", "updated_at"])
                OrderStatusHistory.objects.create(order=linked_order, status="completed", changed_by=request.user.full_name, note=f"Checked out as {sale.invoice_no}")
        return Response(SaleSerializer(sale).data, status=201)

class ReturnViewSet(viewsets.ModelViewSet):
    permission_module = "sales"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = SaleReturnSerializer
    http_method_names = ["get", "head", "options"]
    # Writes stay disabled until per-line refund and stock reconciliation is complete.
    def get_queryset(self):
        return SaleReturn.objects.filter(company=self.request.user.company).order_by("-created_at")

class OrderViewSet(viewsets.ModelViewSet):
    permission_module = "pos"
    permission_classes = [IsAuthenticated, HasModulePermission]
    serializer_class = OrderSerializer
    pagination_class = None

    def get_queryset(self):
        qs = Order.objects.filter(company=self.request.user.company).prefetch_related("items__components").order_by("-created_at")
        return qs

    def create(self, request, *args, **kwargs):
        data = request.data
        if not request.user.company.is_verified or request.user.company.subscription_status != "active":
            return Response({"detail": "This company is not yet verified or its subscription is not active. Contact the platform administrator."}, status=403)
        counter = None
        counter_id = data.get("counterId") or request.headers.get("X-POS-Counter-ID")
        from apps.ops.models import POSCounter, CashierAssignment
        if not counter_id and POSCounter.objects.filter(company=request.user.company, status="active", location__is_active=True).exists():
            raise ValidationError({"register": "Select your assigned POS counter and open its register before completing a sale."})
        if counter_id:
            
            from django.utils import timezone
            from django.db.models import Q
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
        if data.get("customerId") and not Customer.objects.filter(id=data["customerId"], company=request.user.company).exists():
            return Response({"detail": "Customer does not belong to this company."}, status=400)
        table_id = data.get("tableId")
        if table_id:
            from apps.ops.models import Table
            if not Table.objects.filter(id=table_id, company=request.user.company).exists():
                return Response({"detail": "Table does not belong to this company."}, status=400)
        try:
            with transaction.atomic():
                order = Order.objects.create(
                    company=request.user.company,
                    counter=counter,
                    order_no=next_order_no(request.user.company),
                    status=data.get("status", "new"),
                    order_type=data.get("orderType", "dine_in"),
                    table_id=data.get("tableId"),
                    table_name=data.get("tableName") or "",
                    customer_id=data.get("customerId") or None,
                    customer_name=data.get("customerName") or "",
                    customer_phone=data.get("customerPhone") or "",
                    subtotal=data.get("subtotal", 0),
                    discount=data.get("discount", 0),
                    tax=data.get("tax", 0),
                    total=data.get("total", 0),
                    note=data.get("note", ""),
                )
                for item_data in items_in:
                    _create_order_item(order, item_data, request.user.company)
                billable_items = order.items.filter(is_removed=False, is_component=False)
                order.subtotal = sum(item.unit_price * item.quantity for item in billable_items)
                order_level_discount = int(data.get("discount", 0) or 0)
                line_discounts = sum(item.discount for item in billable_items)
                order.discount = line_discounts + order_level_discount
                order.tax = sum(item.tax_amount for item in billable_items)
                order.total = sum(item.total for item in billable_items) - order_level_discount
                if order_level_discount < 0 or order.total < 0:
                    raise ValidationError({"discount": "Order discount cannot exceed the remaining subtotal."})
                for order_item in order.items.filter(is_removed=False):
                    if order_item.product:
                        _deduct_stock(request.user.company, order_item.product, order_item.quantity, order.order_no, request.user.full_name, order_item.sku)
                order.stock_deducted = True
                order.save(update_fields=["subtotal", "discount", "tax", "total", "stock_deducted"])
                _create_kitchen_ticket(order, 'initial', request.user.full_name)
                OrderStatusHistory.objects.create(order=order, status=order.status, changed_by=request.user.full_name, note="Order created")
            return Response(OrderSerializer(order).data, status=201)
        except ValueError as e:
            return Response({"detail": str(e)}, status=400)
        except Product.DoesNotExist:
            return Response({"detail": "One of the products no longer exists."}, status=400)

    def update(self, request, *args, **kwargs):
        order = self.get_object()
        if order.status in ['completed', 'cancelled']:
            return Response({"detail": "Cannot modify a closed order."}, status=400)
        data = request.data
        items_in = data.get("items") or []
        new_items_for_ticket = []
        try:
            with transaction.atomic():
                order.status = data.get("status", order.status)
                order.table_id = data.get("tableId", order.table_id)
                order.table_name = data.get("tableName", order.table_name)
                order.subtotal = data.get("subtotal", order.subtotal)
                order.discount = data.get("discount", order.discount)
                order.tax = data.get("tax", order.tax)
                order.total = data.get("total", order.total)
                order.note = data.get("note", order.note)
                order.save()

                if "items" in data:
                    if not items_in:
                        raise ValidationError({"items": "An order must contain at least one item."})
                    # The cart intentionally sends a fresh client-side key after resume,
                    # not database item IDs. Replace the active item set transactionally
                    # so deal component rows and their stock are reconciled as well.
                    if all(not item_data.get("id") for item_data in items_in):
                        active_items = list(order.items.select_for_update().filter(is_removed=False))
                        if order.stock_deducted:
                            for old_item in active_items:
                                if old_item.product:
                                    _restore_stock(request.user.company, old_item.product, old_item.quantity,
                                                   order.order_no, request.user.full_name, "modified", old_item.sku)
                        for old_item in active_items:
                            old_item.is_removed = True
                            old_item.removed_at = timezone.now()
                            old_item.save(update_fields=["is_removed", "removed_at"])
                        for item_data in items_in:
                            new_item = _create_order_item(order, item_data, request.user.company)
                            new_items_for_ticket.append(new_item)
                        if order.stock_deducted:
                            for active_item in order.items.select_for_update().filter(is_removed=False):
                                if active_item.product:
                                    _deduct_stock(request.user.company, active_item.product, active_item.quantity,
                                                  order.order_no, request.user.full_name, active_item.sku)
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
                                if new_qty != ex.quantity and ex.product and order.stock_deducted:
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
                        for item_id, ex in existing.items():
                            if item_id not in incoming_ids:
                                ex.is_removed = True
                                ex.removed_at = timezone.now()
                                ex.save(update_fields=["is_removed", "removed_at"])
                                if ex.product and order.stock_deducted:
                                    _restore_stock(request.user.company, ex.product, ex.quantity, order.order_no, request.user.full_name, "removed", ex.sku)
                    billable = order.items.filter(is_removed=False, is_component=False)
                    order.subtotal = sum(i.unit_price * i.quantity for i in billable)
                    order.discount = sum(i.discount for i in billable) + int(data.get("discount", 0))
                    order.tax = sum(i.tax_amount for i in billable)
                    order.total = sum(i.total for i in billable) - int(data.get("discount", 0))
                    if order.total < 0:
                        raise ValidationError({"discount": "Order discount cannot exceed the subtotal."})
                    order.save(update_fields=["subtotal", "discount", "tax", "total", "updated_at"])

                if new_items_for_ticket:
                    _create_kitchen_ticket(order, 'addition', request.user.full_name)
                    latest = KitchenTicket.objects.filter(order=order).order_by("-created_at").first()
                    if latest:
                        latest.items.all().delete()
                        for ni in new_items_for_ticket:
                            KitchenTicketItem.objects.create(ticket=latest, order_item=ni, name=ni.name, sku=ni.sku, quantity=ni.quantity, modifiers=ni.modifiers, note=ni.note)
            return Response(OrderSerializer(order).data)
        except ValueError as e:
            return Response({"detail": str(e)}, status=400)

    def partial_update(self, request, *args, **kwargs):
        order = self.get_object()
        data = request.data
        if "items" in data:
            return self.update(request, *args, **kwargs)
        if "status" in data:
            allowed = {choice[0] for choice in Order.STATUS_CHOICES}
            new_status = data["status"]
            if new_status not in allowed:
                raise ValidationError({"status": "Invalid order status."})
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