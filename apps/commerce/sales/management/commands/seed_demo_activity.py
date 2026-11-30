from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from common.commands import OrganizationCommand
from apps.core.accounts.models import User
from apps.finance.payments.models import Payment
from apps.scm.products.models import Product
from apps.scm.purchases.models import PurchaseOrder, Supplier
from apps.scm.purchases.services import PurchaseService
from apps.scm.warehouse.models import Warehouse
from apps.commerce.collection.services import CollectionService
from apps.commerce.sales.models import Customer, CustomerLedger, SalesOrder
from apps.commerce.sales.services import SalesService

# A few weeks of the demo shop (needs seed_accounts, seed_warehouses, seed_products, seed_suppliers and
# seed_customers first). Quantities are in pieces / sheets unless a unit is given: 'pack' (ream, dozen…)
# or 'carton'.

# supplier, [(sku, pieces)], days ago, paid ('full', an amount or None), received?
PURCHASES = [
    ('SUP-001', [('PAPER-OFFSET-80', 20 * 500), ('PAPER-NEWS', 20 * 500), ('PAPER-A4-80', 30 * 500),
                 ('PLATE-150GSM', 3000)], 25, 'full', True),
    ('SUP-002', [('KHATA-200', 300), ('PEN-BALL', 1000)], 20, '15000', True),
    ('SUP-003', [('CARD-WEDDING', 500), ('CARD-HALKHATA', 1000)], 15, None, True),
    ('SUP-001', [('PAPER-OFFSET-80', 10 * 500)], 1, None, False),         # ordered, still on the way
]

# customer, [(sku, quantity[, unit])], days ago, paid ('full', an amount or None), method
SALES = [
    ('CUS-001', [('KHATA-200', 30), ('PEN-BALL', 100), ('PAPER-NEWS', 1, 'pack')], 18, None, 'cash'),
    ('CUS-001', [('PLATE-150GSM', 600)], 0, '1500', 'cash'),               # like the paper memo: old bill + today
    ('CUS-002', [('PAPER-OFFSET-80', 5, 'pack'), ('PAPER-A4-80', 1, 'carton'), ('PAPER-A4-80', 250)], 10,
     'full', 'mobile_banking'),
    ('CUS-003', [('KHATA-200', 120), ('PEN-BALL', 300)], 6, '5000', 'cash'),
    ('CUS-004', [('CARD-HALKHATA', 200), ('CARD-WEDDING', 50)], 3, 'full', 'cash'),
    ('CUS-005', [('KHATA-200', 5), ('PEN-BALL', 10)], 1, 'full', 'cash'),
]

# the school pays part of its due later, at the office
COLLECTIONS = [('CUS-003', '3000', 'cash')]


class Command(OrganizationCommand):
    help = 'Seed demo purchases (received, part paid…), sales (paid, part paid, due) and a due collection'

    @transaction.atomic
    def handle(self, *args, **options):
        if SalesOrder.objects.exists() or PurchaseOrder.objects.exists():
            self.stdout.write('  There are orders already: no demo activity added.')
            return
        user = User.objects.filter(email='owner@erp.com').first()
        shop = Warehouse.objects.get(code='SHOP-01')
        products = {p.sku: p for p in Product.objects.all()}
        now = timezone.now()

        for supplier, lines, days, paid, received in PURCHASES:
            po = PurchaseService.create_order(
                Supplier.objects.get(supplier_code=supplier).id, shop.id,
                [{'product_id': products[sku].id, 'quantity': qty, 'unit_cost': products[sku].cost_price}
                 for sku, qty in lines], user)
            PurchaseService.approve(po.id, user)
            if received:
                PurchaseService.receive_goods(po.id, user)
            if paid == 'full':
                paid = PurchaseOrder.objects.get(id=po.id).total_amount
            if paid:
                PurchaseService.make_payment(po.id, paid, 'cash', user)
            PurchaseOrder.objects.filter(id=po.id).update(created_at=now - timedelta(days=days))
            self.stdout.write(f'  {po.po_number} from {supplier}')

        for customer, lines, days, paid, method in SALES:
            order = SalesService.create_order(
                Customer.objects.get(customer_code=customer).id, shop.id,
                [{'product_id': products[line[0]].id, 'quantity': line[1],
                  'unit_type': line[2] if len(line) > 2 else 'piece'} for line in lines], user)
            SalesService.confirm_order(order.id, user)
            SalesService.ship_order(order.id)
            SalesService.deliver_order(order.id)
            if paid == 'full':
                paid = SalesOrder.objects.get(id=order.id).balance
            if paid:
                SalesService.make_payment(order.id, paid, method, user)
            # as if it happened `days` ago (the ledger keeps its running balances, so the memo still adds up)
            when = now - timedelta(days=days)
            SalesOrder.objects.filter(id=order.id).update(created_at=when, confirmed_at=when, delivered_at=when)
            Payment.objects.filter(sales_order=order).update(created_at=when, date=when.date())
            CustomerLedger.objects.filter(sales_order=order).update(created_at=when)
            self.stdout.write(f'  {order.order_number} to {customer}')

        for customer, amount, method in COLLECTIONS:
            collection = CollectionService.record_collection(
                Customer.objects.get(customer_code=customer).id, amount, method, user, source='office')
            self.stdout.write(f'  {collection.collection_number} from {customer}')

        self.stdout.write(self.style.SUCCESS('Demo activity seeded!'))
