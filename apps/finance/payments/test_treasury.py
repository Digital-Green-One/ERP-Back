from datetime import timedelta
from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone

from apps.finance.payments.models import MoneyAccount
from apps.finance.payments.services import PaymentService
from common.testing import api, make_user, make_warehouse
from .services import TreasuryService


class TreasuryTests(TestCase):

    def setUp(self):
        self.shop = make_warehouse('SHOP')
        self.cash = MoneyAccount.objects.create(code='CASH', name='Shop cash', type='cash', warehouse=self.shop,
                                                opening_balance=D('100'))
        self.bank = MoneyAccount.objects.create(code='BANK', name='Bank', type='bank', is_default=True)
        self.client = api(make_user('acc@test.com', role='accountant'))
        PaymentService.create('receive_from_customer', D('500'), 'cash', warehouse_id=self.shop.id, reference='SALE')
        PaymentService.create('pay_to_supplier', D('50'), 'cash', warehouse_id=self.shop.id, reference='PO')

    def test_balance_is_opening_plus_in_minus_out(self):
        self.assertEqual(TreasuryService.balance(self.cash), D('550'))
        res = self.client.get('/api/v1/treasury/balances/')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(D(res.data['totals_by_type']['cash']), D('550'))

    def test_transfer_moves_money_and_is_limited_to_the_balance(self):
        res = self.client.post('/api/v1/money-transfers/', {
            'from_account': str(self.cash.id), 'to_account': str(self.bank.id), 'amount': '400',
            'reference': 'deposit slip 17'}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((TreasuryService.balance(self.cash), TreasuryService.balance(self.bank)), (D('150'), D('400')))

        too_much = {'from_account': str(self.cash.id), 'to_account': str(self.bank.id), 'amount': '151'}
        self.assertEqual(self.client.post('/api/v1/money-transfers/', too_much, format='json').status_code, 400)
        admin = api(make_user('admin@test.com', superuser=True))
        admin.patch('/api/v1/system/features/treasury.allow_negative_balance/', {'enabled': True}, format='json')
        self.assertEqual(self.client.post('/api/v1/money-transfers/', too_much, format='json').status_code, 201)
        self.assertEqual(TreasuryService.balance(self.cash), D('-1'))

    def test_cash_book_has_opening_running_and_closing_balance(self):
        today = timezone.localdate()
        TreasuryService.transfer(self.cash.id, self.bank.id, D('200'), None)
        res = self.client.get('/api/v1/treasury/cash-book/', {
            'account': str(self.cash.id), 'date_from': str(today), 'date_to': str(today)})
        self.assertEqual(res.status_code, 200, res.data)
        book = res.data
        self.assertEqual(D(book['opening_balance']), D('100'))
        self.assertEqual([D(e['balance']) for e in book['entries']], [D('600'), D('550'), D('350')])
        self.assertEqual(D(book['closing_balance']), D('350'))
        # a later period starts from where this one ended
        tomorrow = today + timedelta(days=1)
        later = self.client.get('/api/v1/treasury/cash-book/', {
            'account': str(self.cash.id), 'date_from': str(tomorrow), 'date_to': str(tomorrow)}).data
        self.assertEqual(D(later['opening_balance']), D('350'))

    def test_module_can_be_switched_off(self):
        admin = api(make_user('admin@test.com', superuser=True))
        self.assertEqual(admin.patch('/api/v1/system/modules/treasury/', {'enabled': False},
                                     format='json').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/treasury/balances/').status_code, 403)
        self.assertEqual(self.client.get('/api/v1/money-accounts/').status_code, 200)   # core stays
        slugs = {r['slug'] for r in self.client.get('/api/v1/reports/catalog/').data}
        self.assertNotIn('cash-balances', slugs)
