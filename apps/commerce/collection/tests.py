from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone

from apps.finance.payments.models import Payment
from apps.commerce.sales.services import SalesService
from common.testing import api, make_user, make_warehouse, make_product, add_stock, make_customer


class CollectionTests(TestCase):

    def setUp(self):
        self.user = make_user('acc@test.com', role='accountant')
        self.client = api(self.user)
        self.wh = make_warehouse()
        self.p = make_product()
        add_stock(self.p, self.wh, 100)
        self.customer = make_customer()
        self.orders = []
        for _ in range(2):
            order = SalesService.create_order(self.customer.id, self.wh.id, [{'product_id': self.p.id, 'quantity': 4}], self.user)
            SalesService.confirm_order(order.id, self.user)
            self.orders.append(order)

    def test_fifo_with_real_method_and_ledger(self):
        res = self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '150', 'method': 'mobile_banking'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(len(res.data['allocations']), 2)
        methods = set(Payment.objects.filter(source='collection').values_list('method', flat=True))
        self.assertEqual(methods, {'mobile_banking'})
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.ledger_balance, D('50'))

    def test_more_than_due_rejected(self):
        res = self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '201', 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_close_day_does_not_double_count(self):
        self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '120', 'method': 'cash'}, format='json')
        res = self.client.post('/api/v1/daily-closings/close-day/', {
            'date': str(timezone.localdate()), 'warehouse_id': str(self.wh.id), 'cash_in_drawer': '120'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(D(res.data['total_collections']), D('120'))
        self.assertEqual(D(res.data['total_cash_sales']), D('0'))
        self.assertEqual(D(res.data['total_due_sales']), D('80'))
        self.assertEqual(D(res.data['expected_cash']), D('120'))
        self.assertEqual(D(res.data['cash_difference']), D('0'))

    def test_customer_dues(self):
        res = self.client.get('/api/v1/daily-closings/customer-dues/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(D(res.data[0]['total_due']), D('200'))
        self.assertEqual(res.data[0]['open_orders'], 2)

    def test_due_orders_shows_what_a_collection_will_pay(self):
        # pay half of the first order, then look at what is still owed, order by order
        self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '50', 'method': 'cash'}, format='json')
        res = self.client.get('/api/v1/collections/due-orders/', {'customer': str(self.customer.id)})
        self.assertEqual(res.status_code, 200, res.data)
        orders = res.data['orders']
        # listed newest first …
        self.assertEqual([o['order_number'] for o in orders], [o.order_number for o in reversed(self.orders)])
        # … but the money went to the oldest order
        oldest = orders[-1]
        self.assertEqual((oldest['amount_paid'], oldest['balance']), (D('50'), oldest['total_amount'] - 50))
        self.assertEqual(oldest['items'][0]['sku'], self.p.sku)
        self.assertEqual(res.data['customer']['total_due'], sum(o['balance'] for o in orders))

        # paying the whole due clears the list
        self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': str(res.data['customer']['total_due']), 'method': 'cash'},
            format='json')
        res = self.client.get('/api/v1/collections/due-orders/', {'customer': str(self.customer.id)})
        self.assertEqual((res.data['orders'], res.data['customer']['total_due']), ([], 0))
