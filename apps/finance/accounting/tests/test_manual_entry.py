from django.test import TestCase

from common.testing import api, make_user
from ..models import Account
from ..selectors import statements
from ..starter import install as install_chart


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
        self.assertTrue(statements.trial_balance()['balanced'])

    def test_system_accounts_keep_their_code_and_type(self):
        receivable = Account.objects.get(code='1200')
        res = self.client.patch(f'/api/v1/accounting/accounts/{receivable.id}/', {'code': '9999'}, format='json')
        self.assertEqual(res.status_code, 400)
        res = self.client.patch(f'/api/v1/accounting/accounts/{receivable.id}/', {'name': 'Debtors'}, format='json')
        self.assertEqual(res.status_code, 200)
