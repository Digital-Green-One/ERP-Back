from decimal import Decimal as D

from django.test import TestCase

from apps.scm.products.models import Inventory
from apps.scm.purchases.models import Supplier, GoodsReceipt
from common.testing import api, make_user, make_warehouse, make_product


class PurchaseTests(TestCase):

    def setUp(self):
        self.client = api(make_user('buyer@test.com', role='purchase'))
        self.wh = make_warehouse()
        self.p = make_product(cost_price=D('0'))
        self.supplier = Supplier.objects.create(supplier_code='S1', company_name='Supplier', phone='1')

    def create_po(self, qty=100, cost='2.00'):
        res = self.client.post('/api/v1/purchase-orders/', {
            'supplier_id': str(self.supplier.id), 'warehouse_id': str(self.wh.id),
            'items': [{'product_id': str(self.p.id), 'quantity': qty, 'unit_cost': cost}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def stock(self):
        return Inventory.objects.get(product=self.p, warehouse=self.wh).quantity

    def test_supplier_code_phone_and_totals(self):
        res = self.client.post('/api/v1/suppliers/', {'company_name': 'Acme', 'phone': '01711000001'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertTrue(res.data['supplier_code'].startswith('SUP-'))
        # the same number typed another way is a duplicate
        res = self.client.post('/api/v1/suppliers/', {'company_name': 'Other', 'phone': '+880 1711-000001'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('already belongs to Acme', str(res.data))
        # what we owe shows on the supplier
        po = self.create_po(qty=10, cost='5.00')
        self.client.post(f"/api/v1/purchase-orders/{po['id']}/approve/")
        res = self.client.get(f'/api/v1/suppliers/{self.supplier.id}/')
        self.assertEqual(D(res.data['total_purchased']), D('50'))
        self.assertEqual(D(res.data['balance_payable']), D('50'))
        self.assertEqual(res.data['open_orders'], 1)
        # delete = deactivate (kept for history)
        self.client.delete(f'/api/v1/suppliers/{self.supplier.id}/')
        self.assertFalse(Supplier.objects.get(id=self.supplier.id).is_active)

    def test_po_line_rules(self):
        def post(items):
            return self.client.post('/api/v1/purchase-orders/', {
                'supplier_id': str(self.supplier.id), 'warehouse_id': str(self.wh.id), 'items': items}, format='json')
        line = {'product_id': str(self.p.id), 'quantity': 5, 'unit_cost': '2.00'}
        self.assertEqual(post([{**line, 'unit_cost': '0'}]).status_code, 400)   # free goods would wreck avg cost
        res = post([line, line])
        self.assertIn('listed twice', str(res.data))
        self.p.is_active = False
        self.p.save()
        self.assertEqual(post([line]).status_code, 400)

    def test_partial_receipts_and_average_cost(self):
        po = self.create_po()
        item_id = po['items'][0]['id']
        self.client.post(f"/api/v1/purchase-orders/{po['id']}/approve/")
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/receive/",
                               {'items': [{'item_id': item_id, 'quantity': 40}]}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['status'], 'partially_received')
        self.assertEqual(self.stock(), D('40'))
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/receive/", {}, format='json')
        self.assertEqual(res.data['status'], 'received')
        self.assertEqual(self.stock(), D('100'))
        self.assertEqual(GoodsReceipt.objects.count(), 2)
        self.p.refresh_from_db()
        self.assertEqual(self.p.cost_price, D('2.0000'))

    def test_cannot_over_receive(self):
        po = self.create_po(qty=10)
        self.client.post(f"/api/v1/purchase-orders/{po['id']}/approve/")
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/receive/",
                               {'items': [{'item_id': po['items'][0]['id'], 'quantity': 11}]}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_return_and_supplier_refund(self):
        po = self.create_po(qty=10, cost='5')
        self.client.post(f"/api/v1/purchase-orders/{po['id']}/approve/")
        self.client.post(f"/api/v1/purchase-orders/{po['id']}/receive/", {}, format='json')
        self.client.post(f"/api/v1/purchase-orders/{po['id']}/make-payment/", {'amount': '50', 'method': 'cash'}, format='json')
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/returns/",
                               {'items': [{'item_id': po['items'][0]['id'], 'quantity': 2}], 'reason': 'broken'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.stock(), D('8'))
        po_data = self.client.get(f"/api/v1/purchase-orders/{po['id']}/").data
        self.assertEqual(D(po_data['balance']), D('-10'))   # supplier owes us 10
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/receive-refund/", {'amount': '10', 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        po_data = self.client.get(f"/api/v1/purchase-orders/{po['id']}/").data
        self.assertEqual(D(po_data['balance']), D('0'))

    def test_overpayment_and_edit_rules(self):
        po = self.create_po(qty=10, cost='5')
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/make-payment/", {'amount': '51', 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 400)
        res = self.client.patch(f"/api/v1/purchase-orders/{po['id']}/", {
            'items': [{'product_id': str(self.p.id), 'quantity': 20, 'unit_cost': '5'}]}, format='json')
        self.assertEqual(D(res.data['total_amount']), D('100'))
        self.client.post(f"/api/v1/purchase-orders/{po['id']}/approve/")
        res = self.client.patch(f"/api/v1/purchase-orders/{po['id']}/", {'notes': 'x'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.delete(f"/api/v1/purchase-orders/{po['id']}/").status_code, 400)
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/cancel/")
        self.assertEqual(res.data['status'], 'cancelled')

    def test_vendor_login_and_portal(self):
        res = self.client.post(f"/api/v1/suppliers/{self.supplier.id}/create-login/",
                               {'email': 'vendor@test.com', 'password': 'Vendor-pass-1'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        draft = self.create_po()
        sent = self.create_po()
        self.client.post(f"/api/v1/purchase-orders/{sent['id']}/approve/")

        login = api().post('/api/v1/auth/login/', {'email': 'vendor@test.com', 'password': 'Vendor-pass-1'}, format='json')
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.data['user']['user_type'], 'vendor')

        self.supplier.refresh_from_db()
        vendor = api(self.supplier.user)
        res = vendor.get('/api/v1/portal/vendor/purchase-orders/')
        ids = [r['id'] for r in res.data['results']]
        self.assertEqual(ids, [sent['id']])
        self.assertNotIn(draft['id'], ids)
        res = vendor.post(f"/api/v1/portal/vendor/purchase-orders/{sent['id']}/acknowledge/", {'note': 'Ship Monday'}, format='json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(vendor.get('/api/v1/purchase-orders/').status_code, 403)
        self.assertEqual(vendor.get('/api/v1/portal/vendor/statement/').status_code, 200)

        # the supplier record shows the login, and switching it off stops sign-in
        record = self.client.get(f"/api/v1/suppliers/{self.supplier.id}/").data
        self.assertEqual((record['has_login'], record['login_email'], record['login_active']),
                         (True, 'vendor@test.com', True))
        self.client.post(f"/api/v1/suppliers/{self.supplier.id}/disable-login/")
        self.assertFalse(self.client.get(f"/api/v1/suppliers/{self.supplier.id}/").data['login_active'])
        login = api().post('/api/v1/auth/login/', {'email': 'vendor@test.com', 'password': 'Vendor-pass-1'}, format='json')
        self.assertEqual(login.status_code, 401)
