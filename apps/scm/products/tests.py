from decimal import Decimal as D

from django.test import TestCase

from apps.core.notifications.models import Notification
from apps.scm.products.models import InventoryLedger, LowStockAlert, Inventory
from apps.scm.products.services import InventoryService, PricingService
from common.sequences import next_number
from apps.scm.purchases.models import PurchaseOrder
from common.testing import api, make_user, make_warehouse, make_product, add_stock


class CostingTests(TestCase):

    def test_weighted_average_cost(self):
        """100 pcs @ 2.00 + 50 pcs @ 2.60 → 2.20 (SRS example)."""
        wh = make_warehouse()
        p = make_product(cost_price=D('0'))
        add_stock(p, wh, 100, D('2.00'))
        add_stock(p, wh, 50, D('2.60'))
        p.refresh_from_db()
        self.assertEqual(p.cost_price, D('2.2000'))
        self.assertEqual(p.last_cost, D('2.6000'))

    def test_retail_and_wholesale_tiers(self):
        p = make_product(retail_price=D('3.00'), wholesale_price=D('2.50'), wholesale_min_qty=10,
                         pack_size=10, pack_price=0)
        self.assertEqual(PricingService.unit_price(p, 'piece', 1), D('3.00'))
        self.assertEqual(PricingService.unit_price(p, 'piece', 10), D('2.50'))
        # a whole pack without its own price is sold at the wholesale rate
        self.assertEqual(PricingService.unit_price(p, 'pack', 1), D('25.00'))
        self.assertEqual(PricingService.unit_price(p, 'piece', 1, 'wholesale'), D('2.50'))

    def test_barcode_detects_unit(self):
        p = make_product(pack_barcode='PACK-1', carton_barcode='CTN-1')
        self.assertEqual(PricingService.lookup_barcode('BC-P1'), (p, 'piece'))
        self.assertEqual(PricingService.lookup_barcode('PACK-1'), (p, 'pack'))
        self.assertEqual(PricingService.lookup_barcode('CTN-1'), (p, 'carton'))
        self.assertEqual(PricingService.lookup_barcode('nope'), (None, None))


class InventoryTests(TestCase):

    def setUp(self):
        self.admin = make_user(superuser=True)
        self.wh = make_warehouse()
        self.p = make_product()

    def test_create_inventory_writes_opening_ledger_and_quantity_is_read_only(self):
        res = api(self.admin).post('/api/v1/inventory/', {
            'product': str(self.p.id), 'warehouse': str(self.wh.id), 'quantity': '40'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        entry = InventoryLedger.objects.get(product=self.p)
        self.assertEqual((entry.movement_type, entry.quantity), ('opening', D('40')))

        res = api(self.admin).patch(f"/api/v1/inventory/{res.data['id']}/", {'quantity': '999', 'min_stock_level': 5}, format='json')
        self.assertEqual(res.status_code, 200)
        inv = Inventory.objects.get(product=self.p)
        self.assertEqual(inv.quantity, D('40'))
        self.assertEqual(inv.min_stock_level, D('5'))

    def test_low_stock_alert_notifies_and_auto_resolves(self):
        make_user('wh@test.com', role='warehouse')
        self.p.min_stock_level = 10
        self.p.save()
        add_stock(self.p, self.wh, 15)
        InventoryService.remove_stock(self.p.id, self.wh.id, 8, movement_type='sale')
        self.assertTrue(LowStockAlert.objects.filter(product=self.p, is_resolved=False).exists())
        self.assertTrue(Notification.objects.filter(category='low_stock', recipient__email='wh@test.com').exists())
        add_stock(self.p, self.wh, 20)
        self.assertFalse(LowStockAlert.objects.filter(product=self.p, is_resolved=False).exists())

    def test_cannot_remove_more_than_stock(self):
        add_stock(self.p, self.wh, 2)
        with self.assertRaises(ValueError):
            InventoryService.remove_stock(self.p.id, self.wh.id, 3)

    def test_duplicate_barcode_rejected(self):
        res = api(self.admin).post('/api/v1/products/', {
            'sku': 'P2', 'name': 'x', 'type': 'finished', 'barcode': 'BC-P1'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_price_rules(self):
        client = api(self.admin)
        base = {'sku': 'P9', 'name': 'x', 'type': 'finished', 'barcode': 'BC-P9'}
        # wholesale above retail
        res = client.post('/api/v1/products/', {**base, 'retail_price': '10', 'wholesale_price': '12'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('wholesale_price', res.data['error'])
        # wholesale minimum without a wholesale price
        res = client.post('/api/v1/products/', {**base, 'retail_price': '10', 'wholesale_min_qty': '12'}, format='json')
        self.assertIn('wholesale_min_qty', res.data['error'])
        # negative price
        res = client.post('/api/v1/products/', {**base, 'retail_price': '-1'}, format='json')
        self.assertEqual(res.status_code, 400)
        # valid, then a partial update that breaks the rule is refused
        res = client.post('/api/v1/products/', {**base, 'retail_price': '10', 'wholesale_price': '8',
                                                'wholesale_min_qty': '12'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        res = client.patch(f"/api/v1/products/{res.data['id']}/", {'retail_price': '5'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_barcodes_generated_when_missing(self):
        from apps.scm.products.barcodes import is_valid_ean13
        client = api(self.admin)
        res = client.post('/api/v1/products/', {
            'sku': 'G1', 'name': 'Generated', 'type': 'finished', 'retail_price': '10',
            'pack_size': 6, 'carton_size': 1}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        codes = [res.data['barcode'], res.data['pack_barcode']]
        for code in codes:
            self.assertTrue(code.startswith('20') and is_valid_ean13(code), code)
        self.assertNotEqual(*codes)
        self.assertEqual(res.data['carton_barcode'], '')   # not sold by the carton
        # a code you type is kept
        res = client.post('/api/v1/products/', {
            'sku': 'G2', 'name': 'Typed', 'type': 'finished', 'barcode': 'MY-CODE-1'}, format='json')
        self.assertEqual(res.data['barcode'], 'MY-CODE-1')
        # the generated pack barcode scans as a pack
        product, unit = PricingService.lookup_barcode(codes[1])
        self.assertEqual((product.sku, unit), ('G1', 'pack'))

    def test_price_history_keeps_one_active_price(self):
        from django.db import IntegrityError, transaction
        from apps.scm.products.models import ProductPrice
        client = api(self.admin)
        res = client.post('/api/v1/products/', {
            'sku': 'H1', 'name': 'History', 'type': 'finished', 'retail_price': '100', 'wholesale_price': '80'},
            format='json')
        pid = res.data['id']
        self.assertEqual(ProductPrice.objects.filter(product_id=pid).count(), 1)

        # a price change closes the old row and opens a new active one, with who/why
        client.patch(f'/api/v1/products/{pid}/', {'retail_price': '120', 'price_change_note': 'Supplier increase'},
                     format='json')
        rows = client.get(f'/api/v1/products/{pid}/prices/').data
        self.assertEqual(len(rows), 2)
        self.assertEqual([r['is_active'] for r in rows], [True, False])   # newest first
        self.assertEqual(rows[0]['retail_price'], '120.00')
        self.assertEqual(rows[0]['note'], 'Supplier increase')
        self.assertEqual(rows[0]['changed_by_name'], self.admin.full_name)
        self.assertIsNotNone(rows[1]['effective_to'])

        # other edits and stock receipts (which move cost) add no price rows
        client.patch(f'/api/v1/products/{pid}/', {'name': 'Renamed'}, format='json')
        InventoryService.receive_at_cost(pid, self.wh.id, 5, D('50'), movement_type='opening')
        self.assertEqual(ProductPrice.objects.filter(product_id=pid).count(), 2)

        # the database refuses a second active price
        with self.assertRaises(IntegrityError), transaction.atomic():
            ProductPrice.objects.create(product_id=pid, retail_price=1, is_active=True)

    def test_sequence_continues_from_existing_numbers(self):
        self.assertEqual(next_number('PO', PurchaseOrder, 'po_number'), 'PO-0001')
        self.assertEqual(next_number('PO', PurchaseOrder, 'po_number'), 'PO-0002')


class ProductListFilterTests(TestCase):
    """The product table's filters and search are applied by the server, over every product."""

    def setUp(self):
        self.client = api(make_user(superuser=True))
        make_product('RAW1', name='Paper roll', type='raw')
        make_product('FIN1', name='Notebook', type='finished')
        make_product('SEMI1', name='Printed sheet', type='semi')
        make_product('OLD1', name='Old pen', type='finished', is_active=False)

    def skus(self, **params):
        res = self.client.get('/api/v1/products/', {'page_size': 100, **params})
        self.assertEqual(res.status_code, 200, res.data)
        rows = res.data['results'] if isinstance(res.data, dict) else res.data
        return {r['sku'] for r in rows}

    def test_type_filter(self):
        self.assertEqual(self.skus(type='raw'), {'RAW1'})
        self.assertEqual(self.skus(type='semi'), {'SEMI1'})
        self.assertEqual(self.skus(type='finished'), {'FIN1', 'OLD1'})

    def test_status_filter(self):
        self.assertEqual(self.skus(is_active='false'), {'OLD1'})
        self.assertEqual(self.skus(is_active='true'), {'RAW1', 'FIN1', 'SEMI1'})

    def test_search_covers_every_product_not_just_one_page(self):
        self.assertEqual(self.skus(search='paper'), {'RAW1'})
        self.assertEqual(self.skus(search='SEMI1'), {'SEMI1'})


class InventoryRecordTests(TestCase):

    def test_second_stock_record_for_same_product_and_warehouse_is_refused_clearly(self):
        from common.testing import make_warehouse
        client = api(make_user(superuser=True))
        product, warehouse = make_product('INV1'), make_warehouse('WHX')
        payload = {'product': str(product.id), 'warehouse': str(warehouse.id), 'quantity': '10'}
        self.assertEqual(client.post('/api/v1/inventory/', payload, format='json').status_code, 201)
        res = client.post('/api/v1/inventory/', payload, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('already has a stock record', str(res.data))
        self.assertIn('stock adjustment', str(res.data))
