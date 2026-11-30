from decimal import Decimal as D

from django.test import TestCase

from apps.scm.manufacturing.models import BillOfMaterials, Machine, ProductionMismatch, ProductionBatch
from apps.scm.products.models import Inventory
from common.testing import api, make_user, make_warehouse, make_product, add_stock


class ProductionTests(TestCase):

    def setUp(self):
        self.supervisor = make_user('sup@test.com', role='supervisor')
        self.operator = make_user('op@test.com', role='operator')
        self.wh = make_warehouse()
        self.raw = make_product('RAW', type='raw', cost_price=D('1.00'), barcode='RAW-BC')
        self.fg = make_product('FG', cost_price=D('0'), barcode='FG-BC')
        add_stock(self.raw, self.wh, 1000, D('1.00'))
        self.bom = BillOfMaterials.objects.create(finished_product=self.fg)
        self.bom.items.create(raw_material=self.raw, quantity_needed=D('1'))
        self.bom.cost_components.create(type='coating', description='chemical', amount=D('0.30'))
        self.bom.cost_components.create(type='electricity', description='power', amount=D('0.20'))
        self.bom.cost_components.create(type='overhead', description='rent', amount=D('50'))  # per batch
        self.machine = Machine.objects.create(code='M1', name='Press 1', warehouse=self.wh, default_bom=self.bom)

    def qty(self, product):
        return Inventory.objects.get(product=product, warehouse=self.wh).quantity

    def test_bulk_produce_costs_and_is_flagged(self):
        res = api(self.supervisor).post('/api/v1/bom/produce/', {
            'bom_id': str(self.bom.id), 'quantity': 100, 'warehouse_id': str(self.wh.id)}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        batch = res.data['data']['batch']
        # 100 × (1.00 raw + 0.30 coating + 0.20 power) + 50 overhead = 200 → 2.00 / unit
        self.assertEqual(D(batch['total_cost']), D('200'))
        self.assertEqual(D(batch['cost_per_unit']), D('2'))
        self.assertTrue(batch['is_flagged'])
        self.assertTrue(ProductionMismatch.objects.filter(type='no_scan_entry').exists())
        self.assertEqual(self.qty(self.fg), D('100'))
        self.assertEqual(self.qty(self.raw), D('900'))

    def test_bom_rules(self):
        client = api(self.supervisor)
        line = {'raw_material_id': str(self.raw.id), 'quantity_needed': '2'}
        # a raw material can't be the finished product
        res = client.post('/api/v1/bom/', {'finished_product': str(self.raw.id), 'items': [line]}, format='json')
        self.assertEqual(res.status_code, 400)
        # a finished product can't be a material; the same material twice is refused
        other_fg = make_product('FG2', barcode='FG2-BC')
        res = client.post('/api/v1/bom/', {'finished_product': str(self.fg.id), 'items': [
            {'raw_material_id': str(other_fg.id), 'quantity_needed': '1'}]}, format='json')
        self.assertEqual(res.status_code, 400)
        res = client.post('/api/v1/bom/', {'finished_product': str(self.fg.id), 'items': [line, line]}, format='json')
        self.assertIn('listed twice', str(res.data))
        # negative cost line
        res = client.post('/api/v1/bom/', {'finished_product': str(self.fg.id), 'items': [line],
                                           'cost_components': [{'type': 'labor', 'description': 'x', 'amount': '-1'}]},
                          format='json')
        self.assertEqual(res.status_code, 400)
        # valid
        res = client.post('/api/v1/bom/', {'finished_product': str(self.fg.id), 'items': [line]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)

    def test_bom_with_history_cannot_be_deleted(self):
        api(self.supervisor).post('/api/v1/bom/produce/', {
            'bom_id': str(self.bom.id), 'quantity': 1, 'warehouse_id': str(self.wh.id)}, format='json')
        res = api(self.supervisor).delete(f'/api/v1/bom/{self.bom.id}/')
        self.assertEqual(res.status_code, 400)
        self.assertIn('production history', str(res.data))
        self.assertTrue(BillOfMaterials.objects.filter(id=self.bom.id).exists())

    def test_bulk_produce_needs_supervisor(self):
        warehouse_user = make_user('w@test.com', role='warehouse')
        res = api(warehouse_user).post('/api/v1/bom/produce/', {
            'bom_id': str(self.bom.id), 'quantity': 1, 'warehouse_id': str(self.wh.id)}, format='json')
        self.assertEqual(res.status_code, 403)

    def test_multi_source_weighted_average(self):
        """Batch Majed @ 2.00 × 100 and Batch Shahadat @ 2.60 × 50 → average 2.20."""
        client = api(self.supervisor)
        for source, raw_cost, qty in (('Majed', '1.50', 100), ('Shahadat', '2.10', 50)):
            res = client.post('/api/v1/bom/produce/', {
                'bom_id': str(self.bom.id), 'quantity': qty, 'warehouse_id': str(self.wh.id),
                'source_name': source,
                'cost_overrides': {'raw_material': raw_cost, 'overhead': '0'},
            }, format='json')
            self.assertEqual(res.status_code, 200, res.data)
        costs = dict(ProductionBatch.objects.values_list('source_name', 'cost_per_unit'))
        self.assertEqual(costs, {'Majed': D('2.0000'), 'Shahadat': D('2.6000')})
        self.fg.refresh_from_db()
        self.assertEqual(self.fg.cost_price, D('2.2000'))

    def start_run(self):
        res = api(self.operator).post('/api/v1/production-runs/start/', {'machine_id': str(self.machine.id)}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data['id']

    def test_scan_counts_and_stocks(self):
        run_id = self.start_run()
        client = api(self.operator)
        for serial in ('S1', 'S2', 'S3'):
            res = client.post('/api/v1/production-runs/scan/', {'run_id': run_id, 'code': 'FG-BC', 'serial': serial}, format='json')
            self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(D(res.data['run']['scanned_quantity']), D('3'))
        self.assertEqual(self.qty(self.fg), D('3'))
        self.assertEqual(self.qty(self.raw), D('997'))

        dup = client.post('/api/v1/production-runs/scan/', {'run_id': run_id, 'code': 'FG-BC', 'serial': 'S1'}, format='json')
        self.assertEqual(dup.status_code, 409)
        wrong = client.post('/api/v1/production-runs/scan/', {'run_id': run_id, 'code': 'RAW-BC'}, format='json')
        self.assertEqual(wrong.status_code, 409)
        self.assertEqual(set(ProductionMismatch.objects.values_list('type', flat=True)), {'duplicate_scan', 'wrong_product'})
        self.assertEqual(self.qty(self.fg), D('3'))

        live = client.get('/api/v1/production/live/')
        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.data['running_runs'][0]['scanned'], D('3'))
        self.assertEqual(live.data['today_total'], D('3'))

    def test_machine_key_scan(self):
        self.start_run()
        res = api().post('/api/v1/production-runs/scan/', {'code': 'FG-BC'}, format='json',
                         HTTP_X_MACHINE_KEY=self.machine.api_key)
        self.assertEqual(res.status_code, 201, res.data)
        res = api().post('/api/v1/production-runs/scan/', {'code': 'FG-BC'}, format='json', HTTP_X_MACHINE_KEY='bad')
        self.assertIn(res.status_code, (401, 403))

    def test_manual_entry_needs_supervisor_and_is_flagged(self):
        run_id = self.start_run()
        res = api(self.operator).post(f'/api/v1/production-runs/{run_id}/manual-entry/', {'quantity': 5, 'reason': 'forgot'}, format='json')
        self.assertEqual(res.status_code, 403)
        res = api(self.supervisor).post(f'/api/v1/production-runs/{run_id}/manual-entry/', {'quantity': 5, 'reason': 'forgot'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.qty(self.fg), D('5'))
        self.assertTrue(ProductionMismatch.objects.filter(type='manual_entry').exists())

    def test_close_with_count_mismatch(self):
        run_id = self.start_run()
        api(self.operator).post('/api/v1/production-runs/scan/', {'run_id': run_id, 'code': 'FG-BC'}, format='json')
        res = api(self.operator).post(f'/api/v1/production-runs/{run_id}/close/', {'counted_quantity': 2}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['status'], 'closed')
        mismatch = ProductionMismatch.objects.get(type='count_mismatch')
        self.assertEqual(mismatch.difference, D('1'))
        # per-batch overhead (50) spread over stock on hand (1 piece)
        self.fg.refresh_from_db()
        self.assertEqual(self.fg.cost_price, D('51.5000'))


class ProduceWarehouseTests(TestCase):

    def test_warehouses_show_how_many_each_can_make(self):
        admin = make_user(superuser=True)
        main, empty = make_warehouse('MAIN'), make_warehouse('EMPTY')
        raw = make_product('RAW', type='raw', cost_price=D('2'))
        fg = make_product('FG')
        add_stock(raw, main, 25, D('2'))
        bom = BillOfMaterials.objects.create(finished_product=fg)
        bom.items.create(raw_material=raw, quantity_needed=D('2'))
        rows = api(admin).get(f'/api/v1/bom/{bom.id}/warehouses/').data
        self.assertEqual([(r['code'], r['max_possible']) for r in rows], [('MAIN', 12), ('EMPTY', 0)])
