from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone

from apps.scm.products.models import MonthlyStockClosing
from apps.commerce.sales.services import SalesService
from common.testing import api, make_user, make_warehouse, make_product, add_stock, make_customer


class ReportTests(TestCase):

    def setUp(self):
        self.admin = make_user(superuser=True)
        self.wh = make_warehouse()
        self.p = make_product()
        add_stock(self.p, self.wh, 100)
        customer = make_customer()
        order = SalesService.create_order(customer.id, self.wh.id, [{'product_id': self.p.id, 'quantity': 30}], self.admin)
        SalesService.confirm_order(order.id, self.admin)

    def test_all_reports_respond(self):
        client = api(self.admin)
        for url in ('dashboard/', 'sales/', 'sales/?group_by=product', 'sales/?group_by=customer',
                    'purchases/', 'profit-loss/', 'stock-valuation/', 'stock-ledger/', 'receivables/',
                    'payables/', 'production/'):
            res = client.get(f'/api/v1/reports/{url}')
            self.assertEqual(res.status_code, 200, (url, getattr(res, 'data', None)))

    def test_profit_loss(self):
        res = api(self.admin).get('/api/v1/reports/profit-loss/')
        self.assertEqual(res.data['net_revenue_excl_tax'], D('750'))
        self.assertEqual(res.data['cost_of_goods_sold'], D('300'))
        self.assertEqual(res.data['gross_profit'], D('450'))

    def test_monthly_stock_ledger_reconciles_and_closes(self):
        month = timezone.localdate().strftime('%Y-%m')
        res = api(self.admin).get(f'/api/v1/reports/stock-ledger/?month={month}')
        row = res.data['rows'][0]
        self.assertEqual((row['opening_qty'], row['in_qty'], row['out_qty'], row['closing_qty']),
                         (D('0'), D('100'), D('30'), D('70')))
        self.assertTrue(row['matches_system'])
        res = api(self.admin).post('/api/v1/reports/stock-ledger/', {'month': month}, format='json')
        self.assertEqual(res.status_code, 201)
        self.assertEqual(MonthlyStockClosing.objects.get().closing_qty, D('70'))

    def test_reports_need_role(self):
        sales = make_user('s@test.com', role='sales')
        self.assertEqual(api(sales).get('/api/v1/reports/profit-loss/').status_code, 403)
        self.assertEqual(api(sales).get('/api/v1/reports/dashboard/').status_code, 200)


class StaffSalesReportTests(TestCase):

    def test_sales_by_staff(self):
        from apps.commerce.sales.services import SalesService
        admin = make_user(superuser=True)
        seller = make_user('seller@test.com', role='sales')
        wh = make_warehouse()
        p = make_product()
        add_stock(p, wh, 100)
        for code, qty in (('C1', 2), ('C2', 1)):
            order = SalesService.create_order(make_customer(code).id, wh.id, [{'product_id': p.id, 'quantity': qty}], seller)
            SalesService.confirm_order(order.id, seller)
        rows = api(admin).get('/api/v1/reports/sales/', {'group_by': 'staff'}).data['rows']
        row = rows[0]
        self.assertEqual((row['created_by__email'], row['orders']), ('seller@test.com', 2))

    def test_report_rows_open_their_orders(self):
        """The filters a report's detail view uses return the orders behind that row."""
        from apps.commerce.sales.services import SalesService
        admin = make_user(superuser=True)
        seller = make_user('seller@test.com', role='sales')
        wh = make_warehouse()
        p, other = make_product(), make_product('P2')
        add_stock(p, wh, 100)
        add_stock(other, wh, 100)
        sold = SalesService.create_order(make_customer().id, wh.id, [{'product_id': p.id, 'quantity': 2}], seller)
        SalesService.confirm_order(sold.id, seller)
        SalesService.create_order(make_customer('C2').id, wh.id, [{'product_id': other.id, 'quantity': 1}], seller)  # draft
        client = api(admin)
        numbers = lambda res: [o['order_number'] for o in res.data['results']]
        self.assertEqual(numbers(client.get('/api/v1/sales-orders/', {'created_by': seller.id, 'sold': 'true'})),
                         [sold.order_number])
        self.assertEqual(numbers(client.get('/api/v1/sales-orders/', {'product': p.id, 'sold': 'true'})),
                         [sold.order_number])
        row = client.get('/api/v1/sales-orders/', {'sold': 'true'}).data['results'][0]
        self.assertEqual(row['created_by_name'], seller.full_name)
        res = client.get('/api/v1/purchase-orders/', {'placed': 'true', 'product': p.id})
        self.assertEqual(res.status_code, 200)
