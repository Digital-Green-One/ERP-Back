from datetime import timedelta
from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.scm.products.models import Inventory
from common.testing import api, make_user, make_warehouse, make_product, add_stock


class StockOpsTests(TestCase):

    def setUp(self):
        self.client = api(make_user('wh@test.com', role='warehouse'))
        self.a = make_warehouse('A')
        self.b = make_warehouse('B')
        self.p = make_product()
        add_stock(self.p, self.a, 50)

    def qty(self, wh):
        return Inventory.objects.filter(product=self.p, warehouse=wh).values_list('quantity', flat=True).first() or D('0')

    def test_transfer_flow(self):
        res = self.client.post('/api/v1/stock-transfers/', {
            'from_warehouse_id': str(self.a.id), 'to_warehouse_id': str(self.b.id),
            'items': [{'product_id': str(self.p.id), 'quantity': 20}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        tid = res.data['id']
        self.assertEqual(self.client.post(f'/api/v1/stock-transfers/{tid}/dispatch/').data['status'], 'in_transit')
        self.assertEqual((self.qty(self.a), self.qty(self.b)), (D('30'), D('0')))
        self.assertEqual(self.client.post(f'/api/v1/stock-transfers/{tid}/receive/').data['status'], 'received')
        self.assertEqual((self.qty(self.a), self.qty(self.b)), (D('30'), D('20')))

    def test_cancel_in_transit_returns_stock(self):
        res = self.client.post('/api/v1/stock-transfers/', {
            'from_warehouse_id': str(self.a.id), 'to_warehouse_id': str(self.b.id), 'dispatch_now': True,
            'items': [{'product_id': str(self.p.id), 'quantity': 20}]}, format='json')
        self.client.post(f"/api/v1/stock-transfers/{res.data['id']}/cancel/")
        self.assertEqual(self.qty(self.a), D('50'))

    def test_stock_count_adjustment(self):
        res = self.client.post('/api/v1/stock-adjustments/', {
            'warehouse_id': str(self.a.id), 'reason': 'count', 'adjusted_at': timezone.now().isoformat(),
            'items': [{'product_id': str(self.p.id), 'counted_quantity': 47}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(D(res.data['items'][0]['difference']), D('-3'))
        self.assertEqual(self.qty(self.a), D('47'))

    def test_damage_and_expiry_need_date_and_time(self):
        body = {'warehouse_id': str(self.a.id), 'reason': 'expired',
                'items': [{'product_id': str(self.p.id), 'quantity_change': -5}]}
        res = self.client.post('/api/v1/stock-adjustments/', body, format='json')           # mandatory
        self.assertEqual(res.status_code, 400)
        self.assertIn('adjusted_at', res.data['error'])
        future = (timezone.now() + timedelta(days=1)).isoformat()
        res = self.client.post('/api/v1/stock-adjustments/', {**body, 'adjusted_at': future}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.qty(self.a), D('50'))                                           # nothing happened
        when = timezone.now() - timedelta(hours=3)
        res = self.client.post('/api/v1/stock-adjustments/', {**body, 'adjusted_at': when.isoformat()}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data['reason'], parse_datetime(res.data['adjusted_at'])), ('expired', when))
        self.assertEqual(self.qty(self.a), D('45'))
        today = str(timezone.localdate())
        found = self.client.get('/api/v1/stock-adjustments/', {'reason': 'expired', 'date_from': today, 'date_to': today})
        self.assertEqual(len(found.data['results']), 1)
