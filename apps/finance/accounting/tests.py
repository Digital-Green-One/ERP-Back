from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from apps.commerce.sales.services import SalesService
from apps.finance.expenses.models import ExpenseCategory
from apps.finance.payments.models import MoneyAccount
from common.testing import add_stock, api, make_customer, make_product, make_user, make_warehouse
from . import posting, reports
from .starter import install as install_chart
from .models import Account, JournalEntry
from .reconciliation import reconcile


class LedgerScenarioTests(TestCase):
    """Opening stock → sale → part payment → expense, checked against the statements."""

    def setUp(self):
        self.user = make_user('acc@test.com', role='accountant')
        self.client = api(self.user)
        self.admin = api(make_user('admin@test.com', superuser=True))
        self.shop = make_warehouse('SHOP')
        self.cash = MoneyAccount.objects.create(code='CASH', name='Shop cash', type='cash', warehouse=self.shop)
        self.product = make_product(cost_price=D('10'), retail_price=D('25'))
        add_stock(self.product, self.shop, 100)                           # 100 × 10 = 1,000 opening stock
        self.customer = make_customer()
        order = SalesService.create_order(self.customer.id, self.shop.id,
                                          [{'product_id': self.product.id, 'quantity': 4}], self.user)
        self.order = SalesService.confirm_order(order.id, self.user)       # sale 100, cost 40
        SalesService.make_payment(self.order.id, D('60'), 'cash', self.user)
        self.rent = ExpenseCategory.objects.create(name='Rent')
        self.expense = self.client.post('/api/v1/expenses/', {
            'category': str(self.rent.id), 'amount': '15', 'method': 'cash', 'warehouse': str(self.shop.id)},
            format='json').data

    def balance(self, code_prefix):
        rows = reports.trial_balance()['rows']
        return sum((r['debit'] - r['credit'] for r in rows if r['code'].startswith(code_prefix)), D('0'))

    def test_statements(self):
        tb = self.client.get('/api/v1/reports/trial-balance/').data
        self.assertTrue(tb['balanced'])
        self.assertEqual(self.balance('1200'), D('40'))           # customer still owes 100 − 60
        self.assertEqual(self.balance('1300'), D('960'))          # 1,000 − 40 sold
        self.assertEqual(self.balance('1100'), D('45'))           # 60 in − 15 rent

        pl = self.client.get('/api/v1/reports/income-statement/').data
        self.assertEqual((D(pl['income']), D(pl['cost_of_sales']), D(pl['gross_profit'])),
                         (D('100'), D('40'), D('60')))
        self.assertEqual((D(pl['operating_expenses']), D(pl['net_profit'])), (D('15'), D('45')))

        bs = self.client.get('/api/v1/reports/balance-sheet/').data
        self.assertTrue(bs['balanced'])
        self.assertEqual((D(bs['total_assets']), D(bs['retained_earnings'])), (D('1045'), D('45')))

    def test_ledger_agrees_with_customer_dues_stock_and_cash(self):
        check = self.client.get('/api/v1/reports/ledger-check/').data
        self.assertTrue(check['all_agree'], check['rows'])

    def test_nothing_is_posted_twice(self):
        before = JournalEntry.objects.count()
        self.assertEqual(posting.post_sale(self.order), posting.post_sale(self.order))
        out = StringIO()
        call_command('post_missing_journals', stdout=out)
        self.assertEqual(JournalEntry.objects.count(), before)
        self.assertIn('0 journal entries posted', out.getvalue())

    def test_void_reverses_the_expense(self):
        self.client.post(f"/api/v1/expenses/{self.expense['id']}/void/", {'reason': 'typed twice'}, format='json')
        self.assertEqual(self.balance('1100'), D('60'))
        original = JournalEntry.objects.get(source_type='expense', event='posted')
        self.assertEqual(original.reversed_by.event, 'voided')
        self.assertTrue(reconcile()['all_agree'])

    def test_turned_off_then_caught_up(self):
        self.admin.patch('/api/v1/system/modules/accounting/', {'enabled': False}, format='json')
        SalesService.make_payment(self.order.id, D('40'), 'cash', self.user)       # not posted while off
        self.assertEqual(self.balance('1200'), D('40'))
        self.assertEqual(self.client.get('/api/v1/reports/trial-balance/').status_code, 403)

        self.admin.patch('/api/v1/system/modules/accounting/', {'enabled': True}, format='json')
        self.assertFalse(reconcile()['all_agree'])
        call_command('post_missing_journals', stdout=StringIO())
        self.assertEqual(self.balance('1200'), D('0'))
        self.assertTrue(reconcile()['all_agree'])

    def test_closed_period_refuses_postings_and_the_business_action(self):
        today = str(timezone.localdate())
        self.admin.patch('/api/v1/system/features/accounting.period_lock/',
                         {'enabled': True, 'config': {'lock_date': today}}, format='json')
        res = self.client.post('/api/v1/expenses/', {
            'category': str(self.rent.id), 'amount': '5', 'method': 'cash', 'date': today}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('closed', str(res.data))
        self.assertEqual(self.balance('1100'), D('45'))                            # nothing half-saved


class ManualEntryTests(TestCase):

    def setUp(self):
        install_chart()                                                   # the chart a company starts with
        self.client = api(make_user('acc@test.com', role='accountant'))
        self.cash = Account.objects.get(code='1100')
        self.capital = Account.objects.get(code='3100')

    def entry(self, debit, credit):
        return self.client.post('/api/v1/accounting/journal-entries/', {
            'description': "Owner's capital", 'lines': [
                {'account': str(self.cash.id), 'debit': debit},
                {'account': str(self.capital.id), 'credit': credit},
            ]}, format='json')

    def test_must_balance_and_can_be_reversed(self):
        self.assertEqual(self.entry('500', '400').status_code, 400)
        res = self.entry('500', '500')
        self.assertEqual(res.status_code, 201, res.data)
        reversal = self.client.post(f"/api/v1/accounting/journal-entries/{res.data['id']}/reverse/", {},
                                    format='json')
        self.assertEqual(reversal.status_code, 201)
        self.assertEqual(self.client.post(f"/api/v1/accounting/journal-entries/{res.data['id']}/reverse/", {},
                                          format='json').status_code, 400)          # only once
        self.assertTrue(reports.trial_balance()['balanced'])

    def test_system_accounts_keep_their_code_and_type(self):
        receivable = Account.objects.get(code='1200')
        res = self.client.patch(f'/api/v1/accounting/accounts/{receivable.id}/', {'code': '9999'}, format='json')
        self.assertEqual(res.status_code, 400)
        res = self.client.patch(f'/api/v1/accounting/accounts/{receivable.id}/', {'name': 'Debtors'}, format='json')
        self.assertEqual(res.status_code, 200)
