from decimal import Decimal as D

from django.test import TestCase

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

    def test_a_collection_is_the_payments_sharing_one_number(self):
        res = self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '120', 'method': 'cash',
            'reference': 'TRX99', 'notes': 'paid by the son'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        number = res.data['collection_number']
        self.assertEqual(res.data['id'], number)
        # two payments (the first order is paid in full, the second in part), both carrying the number
        payments = Payment.objects.filter(source='collection')
        self.assertEqual(sorted(p.reference for p in payments), [number, number])
        self.assertEqual([D(a['amount']) for a in res.data['allocations']], [D('100'), D('20')])
        # the collector's own reference and the notes come back as they were typed
        self.assertEqual((res.data['reference'], res.data['notes']), ('TRX99', 'paid by the son'))
        self.assertEqual(res.data['collector_name'], self.user.full_name)

        listed = self.client.get('/api/v1/collections/').data
        self.assertEqual([r['collection_number'] for r in listed['results']], [number])    # one row, not two
        self.assertEqual(D(listed['results'][0]['amount']), D('120'))
        one = self.client.get(f'/api/v1/collections/{number}/')
        self.assertEqual((one.status_code, D(one.data['amount'])), (200, D('120')))
        self.assertEqual(self.client.get('/api/v1/collections/COL-9999/').status_code, 404)

    def test_numbers_continue_and_each_collection_stays_separate(self):
        pay = lambda amount: self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': amount, 'method': 'cash'}, format='json').data
        first, second = pay('30'), pay('50')
        self.assertNotEqual(first['collection_number'], second['collection_number'])
        rows = self.client.get('/api/v1/collections/').data['results']
        self.assertEqual([D(r['amount']) for r in rows], [D('50'), D('30')])               # newest first

    def test_list_filters_and_search(self):
        other = make_customer('C2')
        order = SalesService.create_order(other.id, self.wh.id, [{'product_id': self.p.id, 'quantity': 2}], self.user)
        SalesService.confirm_order(order.id, self.user)
        self.client.post('/api/v1/collections/', {'customer_id': str(self.customer.id), 'amount': '30',
                                                  'method': 'cash'}, format='json')
        self.client.post('/api/v1/collections/', {'customer_id': str(other.id), 'amount': '20',
                                                  'method': 'mobile_banking'}, format='json')
        names = lambda **q: [r['customer_name'] for r in self.client.get('/api/v1/collections/', q).data['results']]
        self.assertEqual(len(names()), 2)
        self.assertEqual(names(customer=str(other.id)), [other.name])
        self.assertEqual(names(method='cash'), [self.customer.name])
        self.assertEqual(names(search=other.name), [other.name])
        self.assertEqual(len(names(today='true')), 2)
        self.assertEqual(names(date='2000-01-01'), [])

    def test_today_summary_counts_collections_not_payments(self):
        self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '120', 'method': 'cash'}, format='json')   # 2 payments
        res = self.client.get('/api/v1/collections/today-summary/')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual((D(res.data['summary']['total_amount']), res.data['summary']['total_entries']), (D('120'), 1))
        self.assertEqual([(r['method'], r['count']) for r in res.data['by_method']], [('cash', 1)])
        self.assertEqual(res.data['by_collector'][0]['collector__first_name'], self.user.first_name)

    def test_the_books_see_it_and_it_cannot_be_edited(self):
        number = self.client.post('/api/v1/collections/', {
            'customer_id': str(self.customer.id), 'amount': '60', 'method': 'cash'}, format='json').data['id']
        self.assertEqual(self.client.delete(f'/api/v1/collections/{number}/').status_code, 405)
        self.assertEqual(self.client.patch(f'/api/v1/collections/{number}/', {}, format='json').status_code, 405)
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.ledger_balance, D('140'))

    def test_customer_dues(self):
        res = self.client.get('/api/v1/collections/customer-dues/')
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
