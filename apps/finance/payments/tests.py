from datetime import date, datetime, timezone as dt_timezone
from unittest import mock

from django.test import TestCase, override_settings

from .services import PaymentService


class BusinessDateTests(TestCase):

    @override_settings(TIME_ZONE='Asia/Dhaka')
    def test_payment_date_is_the_local_business_date(self):
        # 18:30 UTC on 8 Oct is already 00:30 on 9 Oct in Dhaka (TIME_ZONE):
        # the payment belongs to the 9th, whatever the server's own clock says
        just_after_midnight = datetime(2026, 10, 8, 18, 30, tzinfo=dt_timezone.utc)
        with mock.patch('django.utils.timezone.now', return_value=just_after_midnight):
            payment = PaymentService.create('receive_from_customer', 10, 'cash')
        self.assertEqual(payment.date, date(2026, 10, 9))


class MoneyAccountTests(TestCase):

    def setUp(self):
        from common.testing import make_warehouse
        from .models import MoneyAccount
        self.shop, self.factory = make_warehouse('SHOP'), make_warehouse('FAC')
        self.shop_cash = MoneyAccount.objects.create(code='CASH-SHOP', name='Shop cash', type='cash', warehouse=self.shop)
        self.main_cash = MoneyAccount.objects.create(code='CASH-MAIN', name='Main cash', type='cash', is_default=True)
        self.bank = MoneyAccount.objects.create(code='BANK', name='Bank', type='bank')

    def test_payment_lands_in_the_right_account(self):
        from .services import MoneyAccountService
        self.assertEqual(MoneyAccountService.resolve('cash', self.shop.id), self.shop_cash)    # the shop's drawer
        self.assertEqual(MoneyAccountService.resolve('cash', self.factory.id), self.main_cash)  # no drawer → default
        self.assertEqual(MoneyAccountService.resolve('cheque'), self.bank)                     # the only bank
        self.assertIsNone(MoneyAccountService.resolve('mobile_banking'))                       # none set up
        payment = PaymentService.create('receive_from_customer', 10, 'cash', warehouse_id=self.shop.id)
        self.assertEqual(payment.money_account, self.shop_cash)

    def test_api_keeps_one_default_per_type_and_retires_instead_of_deleting(self):
        from common.testing import api, make_user
        client = api(make_user('acc@test.com', role='accountant'))
        res = client.post('/api/v1/money-accounts/', {'code': 'CASH-2', 'name': 'Office cash', 'type': 'cash',
                                                      'is_default': True}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.main_cash.refresh_from_db()
        self.assertFalse(self.main_cash.is_default)
        self.assertEqual(client.post('/api/v1/money-accounts/', {
            'code': 'BANK-2', 'name': 'Bank 2', 'type': 'bank', 'warehouse': str(self.shop.id)},
            format='json').status_code, 400)                                                    # only cash has a shop
        self.assertEqual(client.delete(f'/api/v1/money-accounts/{self.bank.id}/').status_code, 204)
        self.bank.refresh_from_db()
        self.assertFalse(self.bank.is_active)
