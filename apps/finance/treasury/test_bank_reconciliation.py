import datetime as dt
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone

from apps.finance.accounting.models import Account, AccountMapping, JournalLine
from apps.finance.accounting.services.journal import JournalService
from apps.finance.payments.models import MoneyAccount
from apps.finance.payments.services import PaymentService
from common.events import publish
from common.testing import api, make_organization, make_user
from .models import BankStatementLine
from .services import BankReconciliationService

TODAY = timezone.localdate()


def csv_file(text):
    return SimpleUploadedFile('statement.csv', text.encode(), content_type='text/csv')


class BankReconciliationTests(TestCase):

    def setUp(self):
        self.bank = MoneyAccount.objects.create(code='BANK', name='City Bank', type='bank', is_default=True,
                                                opening_balance=D('1000'))
        publish('finance.money_account_saved', account=self.bank)      # posts the opening balance, as the API does
        self.cash = MoneyAccount.objects.create(code='CASH', name='Drawer', type='cash')
        self.client = api(make_user('acc@test.com', role='accountant'))
        PaymentService.create('receive_from_customer', D('500'), 'bank_transfer', money_account=self.bank,
                              reference='SALE-1', date=TODAY)
        PaymentService.create('pay_to_supplier', D('120'), 'bank_transfer', money_account=self.bank,
                              reference='PO-1', date=TODAY)

    def book(self, amount):
        """The bank account's journal line for this signed amount (money in positive)."""
        return next(l for l in BankReconciliationService.book_lines(self.bank) if l.debit - l.credit == D(amount))

    def import_csv(self, text, account=None):
        return self.client.post('/api/v1/treasury/statement-lines/import/', {
            'money_account': str((account or self.bank).id), 'file': csv_file(text)}, format='multipart')

    def statement(self, *rows):
        return 'date,description,reference,amount\n' + '\n'.join(f"{TODAY},{d},{r},{a}" for d, r, a in rows)

    def test_import_matches_what_the_books_record_and_leaves_the_rest(self):
        res = self.import_csv(self.statement(('Deposit', 'D1', '500'), ('Cheque', 'C1', '-120'), ('Bank fee', 'F1', '-5')))
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data['imported'], res.data['matched']), (3, 2))
        status = self.client.get('/api/v1/treasury/reconciliation/', {'money_account': str(self.bank.id)}).data
        self.assertEqual(D(status['book_balance']), D('1380'))
        self.assertEqual(D(status['statement_balance']), D('1375'))
        self.assertEqual(D(status['difference']), D('5'))
        self.assertEqual([l['description'] for l in status['unmatched_statement']], ['Bank fee'])
        self.assertEqual(status['unmatched_book'], [])
        self.assertFalse(status['reconciled'])

    def test_an_agreeing_statement_is_reconciled(self):
        self.import_csv(self.statement(('Deposit', 'D1', '500'), ('Cheque', 'C1', '-120')))
        status = self.client.get('/api/v1/treasury/reconciliation/', {'money_account': str(self.bank.id)}).data
        self.assertTrue(status['reconciled'], status)

    def test_debit_and_credit_columns_are_read_as_out_and_in(self):
        rows = BankReconciliationService.parse_statement(
            f"date,description,debit,credit\n{TODAY},fee,5,\n{TODAY},deposit,,500\n,,,\n")
        self.assertEqual([r['amount'] for r in rows], [D('-5'), D('500')])
        for bad in ('description,amount\nx,1', 'date,description\n2025-01-01,x', 'date,amount\nnot-a-date,1',
                    'date,amount\n2025-01-01,abc', 'date,amount\n'):
            with self.assertRaises(ValueError, msg=bad):
                BankReconciliationService.parse_statement(bad)

    def test_matching_outside_the_window_is_left_for_hand_matching(self):
        late = TODAY + dt.timedelta(days=10)
        self.import_csv(f"date,description,amount\n{late},Deposit,500\n")
        line = BankStatementLine.objects.get()
        self.assertFalse(line.is_matched)
        book = self.book('500')
        res = self.client.post(f'/api/v1/treasury/statement-lines/{line.id}/match/', {'journal_line': book.id}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertTrue(res.data['is_matched'])
        # a matched line can neither be matched again nor deleted until it is unmatched
        self.assertEqual(self.client.post(f'/api/v1/treasury/statement-lines/{line.id}/match/',
                                          {'journal_line': book.id}, format='json').status_code, 400)
        self.assertEqual(self.client.delete(f'/api/v1/treasury/statement-lines/{line.id}/').status_code, 400)
        self.assertEqual(self.client.post(f'/api/v1/treasury/statement-lines/{line.id}/unmatch/').status_code, 200)
        self.assertEqual(self.client.delete(f'/api/v1/treasury/statement-lines/{line.id}/').status_code, 204)

    def test_a_match_must_have_the_same_amount_on_the_same_account(self):
        self.import_csv(f"date,description,amount\n{TODAY},Odd,77\n")
        line = BankStatementLine.objects.get()
        wrong_amount = self.book('500')
        with self.assertRaisesMessage(ValueError, 'amounts differ'):
            BankReconciliationService.match(line, wrong_amount)
        other = JournalLine.objects.exclude(account__mappings__key=f"money_account:{self.bank.id}").first()
        with self.assertRaisesMessage(ValueError, 'not on this account'):
            BankReconciliationService.match(line, other)

    def test_reversed_and_opening_entries_are_never_offered(self):
        JournalService.reverse(self.book('-120').entry)
        offered = BankReconciliationService.book_lines(self.bank)
        self.assertEqual(sorted(l.debit - l.credit for l in offered), [D('500')])

    def test_cash_accounts_have_no_statement(self):
        res = self.import_csv(self.statement(('Deposit', 'D1', '10')), account=self.cash)
        self.assertEqual(res.status_code, 400)
        self.assertEqual(BankStatementLine.objects.count(), 0)

    def test_reading_the_status_creates_no_accounts(self):
        fresh = MoneyAccount.objects.create(code='B2', name='Second bank', type='bank', opening_balance=D('0'))
        AccountMapping.objects.filter(key=f"money_account:{fresh.id}").delete()
        before = Account.objects.count()
        res = self.client.get('/api/v1/treasury/reconciliation/', {'money_account': str(fresh.id)})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(D(res.data['book_balance']), D('0'))
        self.assertEqual(Account.objects.count(), before)

    def test_rematch_picks_up_postings_made_after_the_import(self):
        self.import_csv(self.statement(('Deposit', 'D2', '40')))
        self.assertEqual(BankStatementLine.objects.filter(journal_line__isnull=False).count(), 0)
        PaymentService.create('receive_from_customer', D('40'), 'bank_transfer', money_account=self.bank,
                              reference='SALE-2', date=TODAY)
        res = self.client.post('/api/v1/treasury/reconciliation/', {'money_account': str(self.bank.id)}, format='json')
        self.assertEqual(res.data, {'matched': 1})

    def test_only_the_accountants_of_the_company_see_its_lines(self):
        self.import_csv(self.statement(('Deposit', 'D1', '500')))
        outsider = api(make_user('clerk@test.com', role='salesperson'))
        self.assertEqual(outsider.get('/api/v1/treasury/statement-lines/').status_code, 403)
        other = make_organization('Other company')
        from common.tenancy import use_organization
        with use_organization(other):
            self.assertEqual(BankStatementLine.objects.count(), 0)
