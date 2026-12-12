from datetime import date
from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone

from apps.core.system.services import feature_config, feature_enabled
from common.testing import api, make_user
from ..models import Account, FiscalYear
from ..selectors import statements
from ..services import JournalService
from ..starter import install as install_chart

THIS_YEAR = timezone.localdate().year
LAST, BEFORE = THIS_YEAR - 1, THIS_YEAR - 2
URL = '/api/v1/accounting/fiscal-years/'


class FiscalYearTests(TestCase):

    def setUp(self):
        install_chart()
        self.client = api(make_user('acc@test.com', role='accountant'))
        self.cash, self.sales, self.rent = (Account.objects.get(code=c) for c in ('1100', '4100', '6900'))

    def post(self, day, debit, credit, amount):
        JournalService.post(day, 'test', [(debit, amount, 0, ''), (credit, 0, amount, '')], is_manual=True)

    def year(self, year, name=None):
        res = self.client.post(URL, {'name': name or f"FY{year}", 'start_date': f"{year}-01-01",
                                     'end_date': f"{year}-12-31"}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data['id']

    def trial(self, date_to):
        return {r['code']: r for r in statements.trial_balance(date_to)['rows']}

    def test_years_cannot_overlap_or_end_before_they_start(self):
        self.year(LAST)
        for body in ({'name': 'Other', 'start_date': f"{LAST}-06-01", 'end_date': f"{THIS_YEAR}-05-31"},
                     {'name': 'FY%d' % LAST, 'start_date': f"{BEFORE}-01-01", 'end_date': f"{BEFORE}-12-31"},
                     {'name': 'Backwards', 'start_date': f"{BEFORE}-12-31", 'end_date': f"{BEFORE}-01-01"}):
            self.assertEqual(self.client.post(URL, body, format='json').status_code, 400, body)

    def test_closing_moves_the_profit_to_retained_earnings_and_locks_the_year(self):
        self.post(date(LAST, 3, 1), self.cash, self.sales, D('1000'))
        self.post(date(LAST, 4, 1), self.rent, self.cash, D('300'))
        year_id = self.year(LAST)
        before = statements.balance_sheet(date(LAST, 12, 31))

        res = self.client.post(f"{URL}{year_id}/close/")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data['is_closed'])
        self.assertTrue(res.data['closing_entry_number'])

        rows = self.trial(date(LAST, 12, 31))
        for code in ('4100', '6900'):                        # income and expenses are zero after closing
            self.assertEqual((rows[code]['debit'], rows[code]['credit']), (D('0'), D('0')))
        self.assertEqual(rows['3300']['credit'], D('700'))   # retained earnings holds the profit
        self.assertTrue(statements.trial_balance(date(LAST, 12, 31))['balanced'])
        # the year still shows its profit, and the balance sheet is unchanged in total
        pl = statements.profit_and_loss(date(LAST, 1, 1), date(LAST, 12, 31))
        self.assertEqual((pl['income'], pl['net_profit']), (D('1000'), D('700')))
        after = statements.balance_sheet(date(LAST, 12, 31))
        self.assertTrue(after['balanced'])
        self.assertEqual((after['total_assets'], after['total_equity']), (before['total_assets'], before['total_equity']))
        # the books are locked up to the last day of the year
        self.assertTrue(feature_enabled('accounting.period_lock'))
        self.assertEqual(feature_config('accounting.period_lock')['lock_date'], f"{LAST}-12-31")
        with self.assertRaisesMessage(ValueError, 'closed'):
            self.post(date(LAST, 12, 30), self.cash, self.sales, D('1'))

    def test_a_loss_goes_to_retained_earnings_as_a_debit(self):
        self.post(date(LAST, 5, 1), self.rent, self.cash, D('400'))
        self.client.post(f"{URL}{self.year(LAST)}/close/")
        self.assertEqual(self.trial(date(LAST, 12, 31))['3300']['debit'], D('400'))

    def test_a_year_closes_only_after_it_ends_and_oldest_first(self):
        current = self.year(THIS_YEAR)
        self.assertEqual(self.client.post(f"{URL}{current}/close/").status_code, 400)       # not over yet
        self.year(BEFORE)
        last = self.year(LAST)
        self.assertEqual(self.client.post(f"{URL}{last}/close/").status_code, 400)          # FY(before) is open
        before_id = FiscalYear.objects.get(name=f"FY{BEFORE}").id
        self.assertEqual(self.client.post(f"{URL}{before_id}/close/").status_code, 200)
        self.assertEqual(self.client.post(f"{URL}{before_id}/close/").status_code, 400)     # already closed
        self.assertEqual(self.client.post(f"{URL}{last}/close/").status_code, 200)

    def test_reopening_reverses_the_closing_and_lowers_the_lock(self):
        self.post(date(LAST, 3, 1), self.cash, self.sales, D('1000'))
        before_id, last_id = self.year(BEFORE), self.year(LAST)
        self.client.post(f"{URL}{before_id}/close/")
        self.client.post(f"{URL}{last_id}/close/")
        self.assertEqual(self.client.post(f"{URL}{before_id}/reopen/").status_code, 400)    # a later year is closed
        self.assertEqual(self.client.delete(f"{URL}{last_id}/").status_code, 400)           # closed: no delete

        res = self.client.post(f"{URL}{last_id}/reopen/")
        self.assertEqual(res.status_code, 200, res.data)
        self.assertFalse(res.data['is_closed'])
        self.assertEqual(self.trial(date(LAST, 12, 31))['4100']['credit'], D('1000'))       # income is back
        retained = self.trial(date(LAST, 12, 31))['3300']
        self.assertEqual((retained['debit'], retained['credit']), (D('0'), D('0')))      # reversed
        self.assertEqual(feature_config('accounting.period_lock')['lock_date'], f"{BEFORE}-12-31")
        self.post(date(LAST, 12, 30), self.cash, self.sales, D('5'))                         # the year is open again
        self.assertEqual(self.client.delete(f"{URL}{last_id}/").status_code, 204)

    def test_reopening_is_refused_while_the_books_are_locked_further(self):
        last_id = self.year(LAST)
        self.client.post(f"{URL}{last_id}/close/")
        from apps.core.system.services import FeatureService
        FeatureService.update('accounting.period_lock', config={'lock_date': f"{THIS_YEAR}-01-31"})
        self.assertEqual(self.client.post(f"{URL}{last_id}/reopen/").status_code, 400)

    def test_only_accountants_manage_fiscal_years(self):
        outsider = api(make_user('clerk@test.com', role='sales'))
        self.assertEqual(outsider.get(URL).status_code, 403)
