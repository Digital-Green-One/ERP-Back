from decimal import Decimal as D

from django.utils import timezone

from apps.scm.manufacturing.models import BillOfMaterials, Machine
from apps.scm.manufacturing.services import ProductionService
from common.testing import add_stock, api, make_product, make_user
from ..models import PieceRate
from .factories import PayrollTestCase


class PieceRateTests(PayrollTestCase):

    def setUp(self):
        super().setUp()
        self.operator_login = make_user('op@test.com', role='operator')
        self.operator = self.employee('Majed', user=self.operator_login)
        raw, self.bottle = make_product('RAW', type='raw', barcode='RAW-BC'), make_product('BTL', barcode='BTL-BC')
        add_stock(raw, self.shop, 100, D('1'))
        bom = BillOfMaterials.objects.create(finished_product=self.bottle)
        bom.items.create(raw_material=raw, quantity_needed=D('1'))
        machine = Machine.objects.create(code='M1', name='Press', warehouse=self.shop, default_bom=bom)
        run = ProductionService.start_run(machine.id, self.operator_login)
        for _ in range(7):
            ProductionService.record_scan(code='BTL-BC', run_id=run.id, user=self.operator_login)
        PieceRate.objects.create(product=self.bottle, rate=D('2.5'))
        self.salary(self.operator, pay_type='piece_rate')
        self.this_month = timezone.localdate().strftime('%Y-%m')

    def test_operator_is_paid_for_scanned_pieces(self):
        slip = self.slip(self.payroll(self.this_month), self.operator)
        self.assertEqual((slip.pieces, slip.gross), (D('7'), D('17.50')))

    def test_piece_pay_needs_manufacturing(self):
        admin = api(make_user('admin@test.com', superuser=True))
        admin.patch('/api/v1/system/modules/manufacturing/', {'enabled': False}, format='json')
        self.assertEqual(self.slip(self.payroll(self.this_month), self.operator).gross, D('0'))
