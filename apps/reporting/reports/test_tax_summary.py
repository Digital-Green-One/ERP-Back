from decimal import Decimal as D
from unittest import mock

from django.test import TestCase

from apps.commerce.sales.services import SalesService
from common.testing import add_stock, api, make_customer, make_product, make_user, make_warehouse


class TaxSummaryTests(TestCase):

    def setUp(self):
        self.admin = make_user(superuser=True)
        wh = make_warehouse()
        taxed = make_product('TAXED', tax_rate=D('10'))
        free = make_product('FREE', tax_rate=D('0'))
        for product in (taxed, free):
            add_stock(product, wh, 100)
        customer = make_customer()
        for product, qty in ((taxed, 30), (taxed, 10), (free, 5)):
            order = SalesService.create_order(customer.id, wh.id, [{'product_id': product.id, 'quantity': qty}], self.admin)
            SalesService.confirm_order(order.id, self.admin)
        # a draft order is not a sale
        SalesService.create_order(customer.id, wh.id, [{'product_id': taxed.id, 'quantity': 50}], self.admin)
        self.taxed_price = taxed.retail_price

    def test_tax_is_grouped_by_rate_and_agrees_with_the_ledger(self):
        res = api(self.admin).get('/api/v1/reports/tax-summary/')
        self.assertEqual(res.status_code, 200, res.data)
        rates = {D(r['tax_rate']): r for r in res.data['by_rate']}
        self.assertEqual(set(rates), {D('0'), D('10')})
        self.assertEqual(rates[D('10')]['lines'], 2)
        self.assertEqual(D(rates[D('10')]['taxable_amount']), 40 * self.taxed_price)
        self.assertEqual(D(rates[D('10')]['tax']), (40 * self.taxed_price / 10).quantize(D('0.01')))
        self.assertEqual(D(rates[D('0')]['tax']), D('0'))
        self.assertEqual(D(res.data['tax_total']), D(rates[D('10')]['tax']))
        ledger = res.data['ledger']
        self.assertEqual(D(ledger['collected']), D(res.data['tax_total']))
        self.assertEqual(D(ledger['owed_at_end']), D(res.data['tax_total']))
        self.assertEqual(D(ledger['reversed']), D('0'))

    def test_the_ledger_part_is_left_out_while_accounting_is_off(self):
        with mock.patch('apps.reporting.reports.views.tax.module_enabled', return_value=False):
            res = api(self.admin).get('/api/v1/reports/tax-summary/')
        self.assertIsNone(res.data['ledger'])
        self.assertTrue(res.data['by_rate'])

    def test_only_accountants_see_it(self):
        self.assertEqual(api(make_user('s@test.com', role='sales')).get('/api/v1/reports/tax-summary/').status_code, 403)
        self.assertEqual(api(make_user('a@test.com', role='accountant')).get('/api/v1/reports/tax-summary/').status_code, 200)
