"""
The whole unified path in one test: purchase → receive → pay the supplier → sell → collect the rest →
payroll approved and paid. Every step must reach the ledger, and the books must balance and agree with the
sub-ledgers (stock, customers, suppliers, money accounts).
"""
from collections import Counter
from datetime import date
from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from apps.finance.payments.models import MoneyAccount
from apps.people.hr.models import Employee
from apps.scm.purchases.models import Supplier
from common.testing import api, make_customer, make_product, make_user, make_warehouse
from ..models import JournalEntry
from ..selectors import statements


class UnifiedFlowTests(TestCase):

    def setUp(self):
        call_command('seed_payroll', stdout=StringIO())
        self.admin = api(make_user('admin@test.com', superuser=True))
        self.accountant = api(make_user('acc@test.com', role='accountant'))
        self.shop = make_warehouse('SHOP')
        self.cash = MoneyAccount.objects.create(code='CASH', name='Cash', type='cash', warehouse=self.shop,
                                                is_default=True)
        self.product = make_product(cost_price=D('0'), retail_price=D('25'))
        self.supplier = Supplier.objects.create(supplier_code='S1', company_name='Supplier', phone='01711000001')
        self.customer = make_customer()

    def balance(self, code):
        row = next((r for r in statements.trial_balance()['rows'] if r['code'] == code), None)
        return (row['debit'] - row['credit']) if row else D('0')

    def test_purchase_sale_collection_and_payroll_reach_the_books(self):
        # purchase 100 pieces at 2.00, receive them, pay the supplier in full
        po = self.admin.post('/api/v1/purchase-orders/', {
            'supplier_id': str(self.supplier.id), 'warehouse_id': str(self.shop.id),
            'items': [{'product_id': str(self.product.id), 'quantity': 100, 'unit_cost': '2.00'}]}, format='json').data
        self.assertEqual(self.admin.post(f"/api/v1/purchase-orders/{po['id']}/approve/").status_code, 200)
        self.assertEqual(self.admin.post(f"/api/v1/purchase-orders/{po['id']}/receive/", {}, format='json')
                         .status_code, 200)
        self.assertEqual(self.balance('1300'), D('200'))                           # inventory
        self.assertEqual(self.balance('2100'), D('-200'))                          # owed to the supplier
        res = self.admin.post(f"/api/v1/purchase-orders/{po['id']}/make-payment/",
                              {'amount': '200', 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.balance('2100'), D('0'))

        # sell 10 pieces (৳250), take ৳100 now, collect the other ৳150 later
        so = self.admin.post('/api/v1/sales-orders/', {
            'warehouse_id': str(self.shop.id), 'customer_id': str(self.customer.id),
            'items': [{'product_id': str(self.product.id), 'quantity': 10}],
            'payment': {'amount': '100', 'method': 'cash'}}, format='json')
        self.assertEqual(so.status_code, 201, so.data)
        self.assertEqual(self.admin.post(f"/api/v1/sales-orders/{so.data['id']}/confirm/").status_code, 200)
        self.assertEqual(self.balance('1200'), D('150'))                           # the customer owes the rest
        res = self.admin.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '150', 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.balance('1200'), D('0'))
        self.assertEqual(self.balance('1300'), D('180'))                           # 90 pieces left at cost 2.00

        # payroll: one employee on ৳10,000 basic (+50% house rent), approved by the accountant and paid
        staff = Employee.objects.create(employee_code='E1', first_name='Rafi', joining_date=date(2026, 1, 1),
                                        warehouse=self.shop)
        hr = api(make_user('hr@test.com', role='hr'))
        res = hr.post('/api/v1/payroll/salaries/', {'employee': str(staff.id), 'effective_from': '2026-01-01',
                                                    'pay_type': 'monthly', 'basic': '10000'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        run = hr.post('/api/v1/payroll/runs/', {'month': '2026-11'}, format='json').data
        self.assertEqual(self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/approve/").status_code, 200)
        self.assertEqual(self.accountant.post(f"/api/v1/payroll/runs/{run['id']}/pay/", {}, format='json')
                         .data['status'], 'paid')
        self.assertEqual(self.balance('6100'), D('15000'))                         # salaries expense
        self.assertEqual(self.balance('2300'), D('0'))                             # and nothing left owing

        # every step posted, the books balance, and agree with the sub-ledgers
        sources = Counter(JournalEntry.objects.values_list('source_type', flat=True))
        self.assertTrue({'stock_move', 'payment', 'sales_order', 'payroll_run'} <= set(sources), sources)
        trial = self.accountant.get('/api/v1/reports/trial-balance/').data
        self.assertTrue(trial['balanced'])
        self.assertEqual(trial['total_debit'], trial['total_credit'])
        self.assertTrue(self.accountant.get('/api/v1/reports/ledger-check/').data['all_agree'])

    def test_returns_adjustments_refunds_and_linked_expenses_keep_the_books_in_step(self):
        """The newer paths: both kinds of customer return, a purchase return and refund, a stock write-off, a PO expense."""
        from django.utils import timezone
        from apps.finance.expenses.models import ExpenseCategory

        po = self.admin.post('/api/v1/purchase-orders/', {
            'supplier_id': str(self.supplier.id), 'warehouse_id': str(self.shop.id),
            'items': [{'product_id': str(self.product.id), 'quantity': 100, 'unit_cost': '2.00'}]}, format='json').data
        self.admin.post(f"/api/v1/purchase-orders/{po['id']}/approve/")
        self.admin.post(f"/api/v1/purchase-orders/{po['id']}/receive/", {}, format='json')
        self.admin.post(f"/api/v1/purchase-orders/{po['id']}/make-payment/", {'amount': '200', 'method': 'cash'},
                        format='json')

        so = self.admin.post('/api/v1/sales-orders/', {
            'warehouse_id': str(self.shop.id), 'customer_id': str(self.customer.id),
            'items': [{'product_id': str(self.product.id), 'quantity': 10}]}, format='json').data
        self.assertEqual(self.admin.post(f"/api/v1/sales-orders/{so['id']}/confirm/").status_code, 200)
        item = so['items'][0]['id']
        now = timezone.now().isoformat()

        def customer_return(quantity, **extra):
            res = self.admin.post(f"/api/v1/sales-orders/{so['id']}/returns/", {
                'items': [{'item_id': item, 'quantity': quantity}], 'returned_at': now, **extra}, format='json')
            self.assertEqual(res.status_code, 201, res.data)
            return res.data

        customer_return(2, refund_method='credit')                                  # resalable: back on the shelf
        customer_return(1, refund_method='cash', return_type='damaged')             # damaged: refunded, not restocked
        self.assertEqual(self.balance('1200'), D('175'))                             # 250 − 2×25 − 1×25 still owed

        # send 5 back to the supplier and get ৳10 of it refunded in cash
        res = self.admin.post(f"/api/v1/purchase-orders/{po['id']}/returns/",
                              {'items': [{'item_id': po['items'][0]['id'], 'quantity': 5}], 'reason': 'broken'},
                              format='json')
        self.assertEqual(res.status_code, 201, res.data)
        res = self.admin.post(f"/api/v1/purchase-orders/{po['id']}/receive-refund/",
                              {'amount': '10', 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)

        # write off 3 pieces found damaged, and book the truck that brought the goods against that purchase
        res = self.admin.post('/api/v1/stock-adjustments/', {
            'warehouse_id': str(self.shop.id), 'reason': 'damage', 'adjusted_at': now,
            'items': [{'product_id': str(self.product.id), 'quantity_change': -3}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        freight = ExpenseCategory.objects.create(name='Freight')
        res = self.admin.post('/api/v1/expenses/', {
            'category': str(freight.id), 'amount': '40', 'method': 'cash', 'warehouse': str(self.shop.id),
            'payee': 'Truck', 'purchase_order': po['id']}, format='json')
        self.assertEqual(res.status_code, 201, res.data)

        trial = self.accountant.get('/api/v1/reports/trial-balance/').data
        self.assertTrue(trial['balanced'], trial)
        check = self.accountant.get('/api/v1/reports/ledger-check/').data
        self.assertTrue(check['all_agree'], check)
