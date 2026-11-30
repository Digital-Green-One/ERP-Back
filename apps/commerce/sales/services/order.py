from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.scm.products.models import Product
from apps.scm.products.services import InventoryService, PricingService, money
from apps.finance.payments.services import PaymentService
from common.events import publish
from common.sequences import next_number
from ..models import SalesOrder, SalesOrderItem, Customer, SalesReturn, SalesReturnItem
from .base import WALK_IN_CODE, ZERO
from .ledger import LedgerService
from .customer import CustomerService


class SalesService:

    @staticmethod
    def get_walk_in_customer():
        customer, _ = Customer.objects.get_or_create(
            customer_code=WALK_IN_CODE,
            defaults={'name': 'Walk-in Customer', 'phone': '0000000000', 'type': 'retail'},
        )
        return customer

    @staticmethod
    def get_price(product, customer_type):
        """Return correct per-piece price based on customer type."""
        return PricingService.piece_price(product, 1, customer_type)

    @staticmethod
    def build_line(product, quantity, unit_type='piece', customer_type='retail',
                   unit_price=None, discount=ZERO):
        """
        Price one cart line. `quantity` is in sale units (pieces, packs or cartons);
        stock always moves in pieces.
        """
        if unit_type not in PricingService.UNIT_TYPES:
            raise ValueError(f"Unknown unit type '{unit_type}'.")
        qty = Decimal(str(quantity))
        if qty <= 0:
            raise ValueError(f"Quantity for {product.sku} must be greater than zero.")
        size = PricingService.unit_size(product, unit_type)
        pieces = qty * size
        if unit_price is not None:
            price = Decimal(str(unit_price))
        else:
            price = PricingService.unit_price(product, unit_type, qty, customer_type)
            # e.g. raw materials usually have only a cost price — selling them would make a ৳0 order
            if price <= 0:
                raise ValueError(
                    f"{product.sku} ({product.name}) has no selling price for {unit_type}. "
                    f"Set its retail / wholesale price in Products first."
                )
        if price < 0:
            raise ValueError('Price cannot be negative.')

        gross = money(qty * price)
        discount = money(discount or 0)
        if discount < 0 or discount > gross:
            raise ValueError(f"Discount for {product.sku} must be between 0 and {gross}.")
        net = gross - discount
        tax = money(net * product.tax_rate / 100)
        cost = money(pieces * product.cost_price)
        return {
            'product': product,
            'sale_unit': unit_type,
            'sale_quantity': qty,
            'sale_unit_price': price,
            'pieces': pieces,
            'piece_price': money(price / size),
            'discount': discount,
            'tax_rate': product.tax_rate,
            'tax': tax,
            'net': net,
            'total': net + tax,
            'cost': cost,
        }

    @staticmethod
    def build_lines(items_data, customer_type, allow_price_override=True):
        lines = []
        for item in items_data:
            product = Product.objects.get(id=item['product_id'])
            if not product.is_active:
                raise ValueError(f"{product.sku} is inactive.")
            lines.append(SalesService.build_line(
                product,
                item['quantity'],
                item.get('unit_type') or 'piece',
                customer_type,
                unit_price=item.get('unit_price') if allow_price_override else None,
                discount=item.get('discount') or ZERO,
            ))
        if not lines:
            raise ValueError('An order needs at least one item.')
        SalesService.check_wholesale_moq(lines, customer_type)
        return lines

    @staticmethod
    def check_wholesale_moq(lines, customer_type):
        """Wholesale / distributor customers must buy at least `wholesale_moq` pieces of a product
        (all lines of the same product added up, so 1 carton + 4 pcs counts as 28)."""
        if customer_type not in PricingService.WHOLESALE_TYPES:
            return
        pieces, products = {}, {}
        for line in lines:
            product = line['product']
            products[product.id] = product
            pieces[product.id] = pieces.get(product.id, ZERO) + line['pieces']
        for product_id, total in pieces.items():
            product = products[product_id]
            if product.wholesale_moq > 0 and total < product.wholesale_moq:
                raise ValueError(
                    f"Wholesale customers must buy at least {product.wholesale_moq.normalize():f} pcs of "
                    f"{product.sku} ({product.name}); this order has {total.normalize():f}."
                )

    @staticmethod
    def write_lines(order, lines, order_discount=ZERO):
        order_discount = money(order_discount or 0)
        for line in lines:
            SalesOrderItem.objects.create(
                sales_order=order,
                product=line['product'],
                quantity=line['pieces'],
                unit_price=line['piece_price'],
                cost_price=line['product'].cost_price,
                sale_unit=line['sale_unit'],
                sale_quantity=line['sale_quantity'],
                sale_unit_price=line['sale_unit_price'],
                discount_amount=line['discount'],
                tax_rate=line['tax_rate'],
                tax_amount=line['tax'],
            )
        subtotal = sum((l['net'] for l in lines), ZERO)
        tax = sum((l['tax'] for l in lines), ZERO)
        cost = sum((l['cost'] for l in lines), ZERO)
        if order_discount < 0 or order_discount > subtotal:
            raise ValueError(f"Discount must be between 0 and {subtotal}.")

        order.subtotal = subtotal
        order.discount_amount = order_discount
        order.tax_amount = tax
        order.total_amount = subtotal - order_discount + tax
        order.total_cost = cost
        order.profit = subtotal - order_discount - cost   # live profit on weighted average cost
        order.save(update_fields=[
            'subtotal', 'discount_amount', 'tax_amount', 'total_amount',
            'total_cost', 'profit', 'updated_at',
        ])
        order.update_payment()
        return order

    @staticmethod
    def check_stock(lines, warehouse_id):
        """Refuse lines that need more pieces than the warehouse holds (same product on several lines adds up)."""
        products, needed = {}, {}
        for line in lines:
            product = line['product']
            products[product.id] = product
            needed[product.id] = needed.get(product.id, ZERO) + line['pieces']
        for product_id, pieces in needed.items():
            product = products[product_id]
            available = InventoryService.get_stock(product.id, warehouse_id)
            if pieces > available:
                raise ValueError(
                    f"Not enough stock for {product.sku} ({product.name}) in this warehouse: "
                    f"available {available.normalize():f} pcs, ordered {pieces.normalize():f} pcs."
                )

    @staticmethod
    def order_prefix(customer):
        return 'SO' if customer.type in ('wholesale', 'distributor') else 'RET'

    @staticmethod
    @transaction.atomic
    def create_order(customer_id, warehouse_id, items_data, user, discount=ZERO, notes='',
                     shipping_address='', channel='manual', allow_price_override=True, customer_data=None):
        """
        Create a draft sales order with automatic retail / wholesale pricing.
        Pass customer_id, or customer_data={"phone", "name", "email"} to find / auto-create the customer.
        """
        customer, _ = CustomerService.resolve(customer_id, customer_data, user)
        if customer is None:
            raise ValueError('Choose a customer (customer_id) or give the customer phone.')
        if not customer.is_active:
            raise ValueError('Customer is inactive.')
        lines = SalesService.build_lines(items_data, customer.type, allow_price_override)
        SalesService.check_stock(lines, warehouse_id)

        order = SalesOrder.objects.create(
            order_number=next_number(SalesService.order_prefix(customer), SalesOrder, 'order_number'),
            customer=customer,
            warehouse_id=warehouse_id,
            order_type=customer.type,
            channel=channel,
            notes=notes,
            shipping_address=shipping_address or customer.address,
            created_by=user if getattr(user, 'is_authenticated', False) else None,
        )
        return SalesService.write_lines(order, lines, discount)

    @staticmethod
    @transaction.atomic
    def update_order(order_id, items_data=None, discount=None, **fields):
        """Edit a draft order. `items_data` replaces all lines."""
        order = SalesOrder.objects.select_for_update(of=('self',)).select_related('customer').get(id=order_id)
        if order.status != 'draft':
            raise ValueError('Only draft orders can be edited.')
        for name in ('warehouse_id', 'notes', 'shipping_address'):
            if name in fields:
                setattr(order, name, fields[name])
        order.save()
        # a new warehouse must also hold the stock, so re-check even if only the warehouse changed
        if items_data is not None or discount is not None or 'warehouse_id' in fields:
            if items_data is None:
                items_data = [
                    {'product_id': i.product_id, 'quantity': i.sale_quantity, 'unit_type': i.sale_unit,
                     'unit_price': i.sale_unit_price, 'discount': i.discount_amount}
                    for i in order.items.all()
                ]
            lines = SalesService.build_lines(items_data, order.customer.type)
            SalesService.check_stock(lines, order.warehouse_id)
            order.items.all().delete()
            SalesService.write_lines(order, lines, order.discount_amount if discount is None else discount)
        return order

    @staticmethod
    @transaction.atomic
    def confirm_order(order_id, user):
        """Confirm order: check credit limit, remove stock, add the amount to the customer's ledger."""
        order = SalesOrder.objects.select_for_update(of=('self',)).select_related('customer').get(id=order_id)

        if order.status != 'draft':
            raise ValueError(f"Cannot confirm order in '{order.status}' status")
        if not order.items.exists():
            raise ValueError('Cannot confirm an empty order.')
        if order.subtotal <= 0:
            raise ValueError('This order is worth ৳0 — set selling prices for its products, then edit the draft.')

        InventoryService.lock((i.product_id, order.warehouse_id) for i in order.items.all())
        LedgerService.lock(order.customer_id)
        customer = Customer.objects.get(id=order.customer_id)
        # only the unpaid part needs credit; money paid when the order was made is already on the ledger
        order.update_payment()
        unpaid = max(order.total_amount - order.amount_paid, ZERO)
        LedgerService.check_credit_limit(customer, unpaid, ledger_debit=order.total_amount)

        total_cost = ZERO
        for item in order.items.select_related('product'):
            # the goods leave now, so they cost what stock costs now (the draft may be days old)
            item.cost_price = item.product.cost_price
            item.save()
            total_cost += item.line_cost
            InventoryService.remove_stock(
                product_id=item.product_id,
                warehouse_id=order.warehouse_id,
                quantity=item.quantity,
                movement_type='sale',
                reference=order.order_number,
                user=user,
                unit_cost=item.cost_price,
            )

        order.status = 'confirmed'
        order.confirmed_at = timezone.now()
        order.total_cost = total_cost
        order.profit = order.subtotal - order.discount_amount - total_cost
        order.save(update_fields=['status', 'confirmed_at', 'total_cost', 'profit', 'updated_at'])
        LedgerService.post(
            order.customer_id, 'sale', debit=order.total_amount, sales_order=order,
            reference=order.order_number, description='Sales order confirmed', user=user,
        )
        publish('sales.order_completed', order=order)
        return order

    @staticmethod
    @transaction.atomic
    def ship_order(order_id, carrier='', tracking_number='', shipping_address=''):
        order = SalesOrder.objects.select_for_update().get(id=order_id)
        if order.status != 'confirmed':
            raise ValueError('Only confirmed orders can be shipped')
        order.status = 'shipped'
        order.shipped_at = timezone.now()
        order.carrier = carrier or order.carrier
        order.tracking_number = tracking_number or order.tracking_number
        order.shipping_address = shipping_address or order.shipping_address
        order.save(update_fields=['status', 'shipped_at', 'carrier', 'tracking_number', 'shipping_address', 'updated_at'])
        return order

    @staticmethod
    @transaction.atomic
    def deliver_order(order_id):
        order = SalesOrder.objects.select_for_update().get(id=order_id)
        if order.status != 'shipped':
            raise ValueError('Only shipped orders can be delivered')
        order.status = 'delivered'
        order.delivered_at = timezone.now()
        order.save(update_fields=['status', 'delivered_at', 'updated_at'])
        return order

    @staticmethod
    @transaction.atomic
    def cancel_order(order_id, user, reason=''):
        """Cancel and put the stock back. Delivered sales must be returned instead."""
        order = SalesOrder.objects.select_for_update().get(id=order_id)
        if order.status not in ('draft', 'confirmed', 'shipped'):
            raise ValueError(f"Cannot cancel an order in '{order.status}' status. Create a return instead.")
        if order.amount_paid > 0:
            raise ValueError('This order has payments. Refund them (return) before cancelling.')

        if order.status in ('confirmed', 'shipped'):
            InventoryService.lock((i.product_id, order.warehouse_id) for i in order.items.all())
            LedgerService.lock(order.customer_id)
            for item in order.items.all():
                qty = item.quantity - item.returned_quantity
                if qty > 0:
                    InventoryService.add_stock(
                        item.product_id, order.warehouse_id, qty,
                        movement_type='sale_cancel', reference=order.order_number, user=user,
                        unit_cost=item.cost_price, notes=reason,
                    )
            LedgerService.post(
                order.customer_id, 'cancel', credit=order.total_amount - order.returned_amount,
                sales_order=order, reference=order.order_number, description=reason or 'Order cancelled',
                user=user,
            )
            publish('sales.order_cancelled', order=order, amount=order.total_amount - order.returned_amount)

        order.status = 'cancelled'
        order.cancelled_at = timezone.now()
        order.cancel_reason = reason
        order.save(update_fields=['status', 'cancelled_at', 'cancel_reason', 'updated_at'])
        order.update_payment()
        return order

    @staticmethod
    @transaction.atomic
    def make_payment(order_id, amount, method, user, source='manual', reference='', notes=''):
        """Record payment from customer (also credits the customer ledger)."""
        order = SalesOrder.objects.select_for_update().get(id=order_id)
        amount = money(amount)
        if order.status == 'cancelled':
            raise ValueError('Cannot take payment for a cancelled order.')
        if amount <= 0:
            raise ValueError('Payment amount must be greater than zero.')
        if amount > order.balance:
            raise ValueError(f"Payment {amount} is more than the balance due ({order.balance}).")

        LedgerService.lock(order.customer_id)
        payment = PaymentService.create(
            'receive_from_customer', amount, method, user,
            sales_order=order, source=source, reference=reference, notes=notes,
        )
        order.update_payment()
        LedgerService.post(
            order.customer_id, 'payment', credit=amount, sales_order=order, payment=payment,
            reference=payment.payment_number, description=f"{payment.get_method_display()} for {order.order_number}",
            user=user,
        )
        return payment

    @staticmethod
    @transaction.atomic
    def create_return(order_id, user, items=None, reason='', refund_method='credit',
                      restock=True, returned_at=None, return_type='market_return'):
        """
        Return goods from a confirmed/shipped/delivered order.
        items=[{"item_id", "quantity"}] in pieces; omit to return everything not yet returned.
        refund_method='credit' lowers the due; any other method pays money back if already paid.
        returned_at = when the goods came back (date and time); the API makes it mandatory.
        return_type = market_return / exchange / damaged / expired. Damaged and expired goods are never
        put back into sellable stock, whatever `restock` says.
        """
        order = SalesOrder.objects.select_for_update(of=('self',)).select_related('customer').get(id=order_id)
        if order.status not in ('confirmed', 'shipped', 'delivered'):
            raise ValueError(f"Cannot return goods from an order in '{order.status}' status.")
        if return_type not in dict(SalesReturn.TYPE_CHOICES):
            raise ValueError(f"Unknown return type '{return_type}'.")
        returned_at = returned_at or timezone.now()
        if returned_at > timezone.now() + timedelta(minutes=5):
            raise ValueError('The return date and time cannot be in the future.')
        if returned_at < order.created_at:
            raise ValueError(f"The goods cannot come back before the sale ({order.order_number}).")
        if return_type in SalesReturn.NOT_RESALABLE:
            restock = False
        if refund_method == 'credit' and order.customer.customer_code == WALK_IN_CODE:
            raise ValueError('Walk-in returns must be refunded (cash/card/mobile), not credited.')

        order_items = {str(i.id): i for i in order.items.select_related('product')}
        if items:
            lines = []
            for line in items:
                item = order_items.get(str(line['item_id']))
                if item is None:
                    raise ValueError(f"Item {line['item_id']} is not on this order.")
                lines.append((item, Decimal(str(line['quantity']))))
        else:
            lines = [(i, i.quantity - i.returned_quantity) for i in order_items.values()
                     if i.quantity > i.returned_quantity]
        if not lines:
            raise ValueError('Nothing left to return on this order.')

        # Share of the order-level discount that belongs to each returned piece
        discount_ratio = Decimal('1')
        if order.subtotal > 0 and order.discount_amount > 0:
            discount_ratio = 1 - order.discount_amount / order.subtotal

        if restock:
            InventoryService.lock((item.product_id, order.warehouse_id) for item, _ in lines)
        LedgerService.lock(order.customer_id)
        ret = SalesReturn.objects.create(
            return_number=next_number('SR', SalesReturn, 'return_number'),
            returned_at=returned_at,
            return_type=return_type,
            sales_order=order,
            warehouse_id=order.warehouse_id,
            reason=reason,
            refund_method=refund_method,
            restocked=restock,
            created_by=user,
        )
        total_amount = total_cost = profit_drop = ZERO
        for item, qty in lines:
            returnable = item.quantity - item.returned_quantity
            if qty <= 0 or qty > returnable:
                raise ValueError(f"Can return at most {returnable} of {item.product.sku}.")
            per_piece_net = (item.total - item.tax_amount) / item.quantity
            per_piece_tax = item.tax_amount / item.quantity
            net_share = qty * per_piece_net * discount_ratio
            amount = money(net_share + qty * per_piece_tax)
            cost = money(qty * item.cost_price)

            if restock:
                InventoryService.add_stock(
                    item.product_id, order.warehouse_id, qty,
                    movement_type='sale_return', reference=ret.return_number, user=user,
                    unit_cost=item.cost_price, notes=reason,
                )
            SalesReturnItem.objects.create(
                sales_return=ret, order_item=item, product=item.product,
                quantity=qty, amount=amount, cost=cost,
            )
            item.returned_quantity += qty
            item.save(update_fields=['returned_quantity', 'updated_at'])
            total_amount += amount
            total_cost += cost
            profit_drop += money(net_share) - cost

        order.returned_amount += total_amount
        order.total_cost -= total_cost
        order.profit -= profit_drop
        order.save(update_fields=['returned_amount', 'total_cost', 'profit', 'updated_at'])
        order.update_payment()
        LedgerService.post(
            order.customer_id, 'return', credit=total_amount, sales_order=order,
            reference=ret.return_number, description=reason or 'Goods returned', user=user,
        )

        refund = ZERO
        if refund_method != 'credit' and order.balance < 0:
            refund = min(-order.balance, total_amount)
            payment = PaymentService.create(
                'refund_to_customer', refund, refund_method, user,
                sales_order=order, source='return', reference=ret.return_number, notes=reason,
            )
            order.update_payment()
            LedgerService.post(
                order.customer_id, 'refund', debit=refund, sales_order=order, payment=payment,
                reference=ret.return_number, description='Refund paid', user=user,
            )

        ret.total_amount = total_amount
        ret.total_cost = total_cost
        ret.refund_paid = refund
        ret.save(update_fields=['total_amount', 'total_cost', 'refund_paid', 'updated_at'])
        publish('sales.return_created', sales_return=ret)
        return ret

    @staticmethod
    def build_invoice(order):
        """Printable invoice / cash memo data."""
        from apps.finance.payments.models import Payment

        warehouse = order.warehouse
        payments = Payment.objects.filter(sales_order=order).order_by('created_at')
        return {
            'invoice_number': order.order_number,
            'date': order.created_at,
            'status': order.status,
            'channel': order.channel,
            'store': {'code': warehouse.code, 'name': warehouse.name, 'address': warehouse.address},
            'customer': {
                'id': str(order.customer_id),
                'code': order.customer.customer_code,
                'name': order.customer.name,
                'phone': order.customer.phone,
                'address': order.customer.address,
            },
            'sold_by': order.created_by.full_name if order.created_by else None,
            'items': [
                {
                    'product': i.product.name,
                    'sku': i.product.sku,
                    'unit': i.sale_unit,
                    'quantity': i.sale_quantity,
                    'unit_price': i.sale_unit_price,
                    'pieces': i.quantity,
                    'discount': i.discount_amount,
                    'tax_rate': i.tax_rate,
                    'tax': i.tax_amount,
                    'total': i.total,
                    'returned_pieces': i.returned_quantity,
                }
                for i in order.items.select_related('product')
            ],
            'subtotal': order.subtotal,
            'discount': order.discount_amount,
            'tax': order.tax_amount,
            'total': order.total_amount,
            'returned': order.returned_amount,
            'paid': order.amount_paid,
            'balance_due': order.balance,
            'payments': [
                {'number': p.payment_number, 'type': p.type, 'method': p.method, 'amount': p.amount, 'date': p.date}
                for p in payments
            ],
            'customer_total_due': order.customer.ledger_balance,
            **SalesService._memo_figures(order),
            'memo': SalesService._memo_header(order),
        }

    @staticmethod
    def _memo_figures(order):
        """
        The cash memo's money lines, as they stood when this sale was made (later sales and payments of the
        customer don't change an old memo): what they owed before (আগের বিল), that plus this sale, and what
        was still owed after this sale's payments.
        """
        from ..models import CustomerLedger

        sale = (CustomerLedger.objects.filter(sales_order=order, entry_type='sale')
                .order_by('created_at').first())
        if sale is None:            # walk-in customer, or not confirmed yet: no ledger
            previous = Decimal('0')
        else:
            previous = sale.balance_after - sale.debit
        this_sale = order.total_amount - order.returned_amount
        grand_total = previous + this_sale
        return {
            'previous_due': previous,
            'grand_total': grand_total,
            'due_after': grand_total - order.amount_paid,
        }

    @staticmethod
    def _memo_header(order):
        """Who prints the memo: the company's memo settings, and the shop's own address and phone."""
        from common.tenancy import current_organization

        org = current_organization()
        memo = dict(org.memo or {}) if org else {}
        warehouse = order.warehouse
        return {
            'shop_name': memo.get('shop_name') or (org.name if org else warehouse.name),
            'top_line': memo.get('top_line', ''),
            'title': memo.get('title', ''),
            'proprietor': memo.get('proprietor', ''),
            'phones': memo.get('phones') or (org.phone if org else ''),
            'tagline': memo.get('tagline', ''),
            'footer_note': memo.get('footer_note', ''),
            'address': warehouse.address or (org.address if org else ''),
            'branch': warehouse.name,
            'language': memo.get('language') or (org.language if org else 'en'),
            'currency_symbol': org.currency_symbol if org else '৳',
        }
