"""
End-to-end stock & cost flow through the API, the way it is used day to day:
product created once → opening stock → PO from two suppliers → manufacturing → sale / returns.
"""
from decimal import Decimal as D

from django.test import TestCase

from apps.scm.products.models import Inventory, Product, ProductPrice
from apps.scm.purchases.models import Supplier
from common.testing import api, make_user, make_warehouse


class StockAndCostFlowTests(TestCase):

    def setUp(self):
        self.admin = make_user(superuser=True)
        self.client = api(self.admin)
        self.wh = make_warehouse()
        res = self.client.post('/api/v1/products/', {
            'sku': 'SOAP', 'name': 'Soap', 'type': 'finished', 'unit': 'pcs', 'retail_price': '50'},
            format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.soap = res.data['id']

    def product(self, pid=None):
        return Product.objects.get(id=pid or self.soap)

    def stock(self, pid=None):
        return sum(i.quantity for i in Inventory.objects.filter(product_id=pid or self.soap))

    def opening(self, pid, qty, warehouse=None):
        # opening stock is valued at the cost price given on the product
        res = self.client.post('/api/v1/inventory/', {
            'product': str(pid), 'warehouse': str((warehouse or self.wh).id), 'quantity': str(qty)}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res

    def purchase(self, supplier_name, pid, qty, cost):
        supplier = Supplier.objects.create(company_name=supplier_name, supplier_code=supplier_name.upper().replace(' ', '-'))
        res = self.client.post('/api/v1/purchase-orders/', {
            'supplier_id': str(supplier.id), 'warehouse_id': str(self.wh.id),
            'items': [{'product_id': str(pid), 'quantity': str(qty), 'unit_cost': str(cost)}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        po = res.data
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/approve/")
        self.assertEqual(res.status_code, 200, res.data)
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/receive/", {}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['status'], 'received')
        return res.data

    def test_soap_example(self):
        # product cost 40 → opening 50 @ 40
        self.client.patch(f'/api/v1/products/{self.soap}/', {'cost_price': '40'}, format='json')
        self.opening(self.soap, 50)
        self.assertEqual((self.stock(), self.product().cost_price), (D('50'), D('40')))

        # PO A: 100 @ 30 → 5000 / 150
        self.purchase('Supplier A', self.soap, 100, 30)
        self.assertEqual((self.stock(), self.product().cost_price), (D('150'), D('33.3333')))

        # PO B: 100 @ 34 → 8400 / 250
        self.purchase('Supplier B', self.soap, 100, 34)
        self.assertEqual((self.stock(), self.product().cost_price), (D('250'), D('33.6000')))

        # manufacture 200 @ 28 (oil 20 + labour 8 per piece)
        oil = self.client.post('/api/v1/products/', {
            'sku': 'OIL', 'name': 'Oil', 'type': 'raw', 'unit': 'kg'}, format='json').data['id']
        self.purchase('Oil Co', oil, 200, 20)
        res = self.client.post('/api/v1/bom/', {
            'finished_product': self.soap, 'description': 'Soap recipe',
            'items': [{'raw_material_id': oil, 'quantity_needed': '1'}],
            'cost_components': [{'type': 'labor', 'description': 'labour', 'amount': '8', 'basis': 'per_unit'}],
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        res = self.client.post('/api/v1/bom/produce/', {
            'bom_id': res.data['id'], 'quantity': '200', 'warehouse_id': str(self.wh.id)}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(D(res.data['data']['cost_per_unit']), D('28'))
        self.assertEqual(self.stock(oil), D('0'))

        soap = self.product()
        self.assertEqual(self.stock(), D('450'))
        self.assertEqual(soap.cost_price, D('31.1111'))     # 14000 / 450
        self.assertEqual(soap.last_cost, D('28.0000'))
        # selling price never moves by itself
        self.assertEqual(soap.retail_price, D('50.00'))
        self.assertEqual(ProductPrice.objects.filter(product_id=self.soap).count(), 1)

        # the product page history shows where each lot came from and the average cost after it
        rows = self.client.get(f'/api/v1/products/{self.soap}/ledger/').data['results']
        history = [(r['movement_type'], r['quantity'], r['avg_cost_after']) for r in reversed(rows)]
        self.assertEqual(history, [
            ('opening', '50.000', '40.0000'), ('purchase', '100.000', '33.3333'),
            ('purchase', '100.000', '33.6000'), ('production_in', '200.000', '31.1111'),
        ])

    def test_opening_without_cost_uses_product_cost(self):
        Product.objects.filter(id=self.soap).update(cost_price=D('12'))
        res = self.client.post('/api/v1/inventory/', {
            'product': self.soap, 'warehouse': str(self.wh.id), 'quantity': '10'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.product().cost_price, D('12'))

    def test_purchase_return_keeps_average_cost_right(self):
        # 100 @ 30 then 100 @ 40 → avg 35; returning the 100 @ 40 leaves 100 that really cost 30
        self.purchase('Supplier A', self.soap, 100, 30)
        po = self.purchase('Supplier B', self.soap, 100, 40)
        self.assertEqual(self.product().cost_price, D('35'))
        res = self.client.post(f"/api/v1/purchase-orders/{po['id']}/returns/", {
            'items': [{'item_id': po['items'][0]['id'], 'quantity': '100'}], 'reason': 'damaged'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.stock(), D('100'))
        self.assertEqual(self.product().cost_price, D('30'))

    def make_bom(self, material_qty=1):
        oil = self.client.post('/api/v1/products/', {
            'sku': 'OIL', 'name': 'Oil', 'type': 'raw', 'unit': 'kg'}, format='json').data['id']
        res = self.client.post('/api/v1/bom/', {
            'finished_product': self.soap, 'items': [{'raw_material_id': oil, 'quantity_needed': str(material_qty)}],
        }, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return oil, res.data['id']

    def test_production_short_of_materials_changes_nothing(self):
        oil, bom = self.make_bom()
        self.purchase('Oil Co', oil, 50, 20)
        res = self.client.post('/api/v1/bom/produce/', {
            'bom_id': bom, 'quantity': '60', 'warehouse_id': str(self.wh.id)}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('Not enough Oil', res.data['error'])
        self.assertEqual((self.stock(oil), self.stock()), (D('50'), D('0')))

    def test_inactive_product_cannot_be_produced(self):
        oil, bom = self.make_bom()
        self.purchase('Oil Co', oil, 50, 20)
        Product.objects.filter(id=self.soap).update(is_active=False)
        res = self.client.post('/api/v1/bom/produce/', {
            'bom_id': bom, 'quantity': '10', 'warehouse_id': str(self.wh.id)}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.stock(oil), D('50'))

    def test_sale_cost_is_taken_when_confirmed(self):
        from common.testing import make_customer
        self.purchase('Supplier A', self.soap, 10, 30)
        customer = make_customer()
        order = self.client.post('/api/v1/sales-orders/', {
            'customer_id': str(customer.id), 'warehouse_id': str(self.wh.id),
            'items': [{'product_id': self.soap, 'quantity': 10}]}, format='json').data
        # more stock arrives at a higher cost before the draft is confirmed → average 35
        self.purchase('Supplier B', self.soap, 10, 40)
        res = self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        self.assertEqual(res.status_code, 200, res.data)
        from apps.commerce.sales.models import SalesOrder
        sold = SalesOrder.objects.get(id=order['id'])
        self.assertEqual(sold.total_cost, D('350.00'))
        self.assertEqual(sold.profit, D('150.00'))   # 10 × 50 − 350
        # selling never moves the average
        self.assertEqual(self.product().cost_price, D('35'))
