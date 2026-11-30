from datetime import timedelta
from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.scm.products.models import Inventory
from apps.commerce.sales.models import CustomerLedger
from common.testing import api, make_user, make_warehouse, make_product, add_stock, make_customer


class SalesOrderTests(TestCase):

    def setUp(self):
        self.user = make_user('sales@test.com', role='sales')
        self.client = api(self.user)
        self.wh = make_warehouse()
        self.p = make_product(tax_rate=D('5'))
        add_stock(self.p, self.wh, 50)
        self.customer = make_customer(type='wholesale')

    def create(self, qty=10, **extra):
        body = {'customer_id': str(self.customer.id), 'warehouse_id': str(self.wh.id),
                'items': [{'product_id': str(self.p.id), 'quantity': qty}], **extra}
        res = self.client.post('/api/v1/sales-orders/', body, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        return res.data

    def stock(self):
        return Inventory.objects.get(product=self.p, warehouse=self.wh).quantity

    def test_wholesale_price_tax_and_discount(self):
        order = self.create(qty=10, discount='10')
        # 10 × 20 wholesale = 200, tax 5% = 10, order discount 10 → 200
        self.assertEqual(D(order['subtotal']), D('200'))
        self.assertEqual(D(order['tax_amount']), D('10'))
        self.assertEqual(D(order['total_amount']), D('200'))
        self.assertEqual(D(order['profit']), D('90'))   # 200 - 10 discount - 100 cost

    def test_confirm_cancel_restores_stock_and_ledger(self):
        order = self.create()
        self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        self.assertEqual(self.stock(), D('40'))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.ledger_balance, D('210'))
        res = self.client.post(f"/api/v1/sales-orders/{order['id']}/cancel/", {'reason': 'changed mind'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(self.stock(), D('50'))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.ledger_balance, D('0'))
        self.assertEqual(res.data['balance'], '0.00')

    def test_status_cannot_be_patched(self):
        order = self.create()
        self.client.patch(f"/api/v1/sales-orders/{order['id']}/", {'status': 'delivered'}, format='json')
        res = self.client.get(f"/api/v1/sales-orders/{order['id']}/")
        self.assertEqual(res.data['status'], 'draft')

    def test_product_without_selling_price_rejected(self):
        raw = make_product('RM1', type='raw', retail_price=D('0'), wholesale_price=D('0'),
                           pack_price=D('0'), carton_price=D('0'))
        body = {'customer_id': str(self.customer.id), 'warehouse_id': str(self.wh.id),
                'items': [{'product_id': str(raw.id), 'quantity': 1}]}
        res = self.client.post('/api/v1/sales-orders/', body, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertIn('no selling price', str(res.data))

    def post_order(self, qty, **extra):
        body = {'customer_id': str(self.customer.id), 'warehouse_id': str(self.wh.id),
                'items': [{'product_id': str(self.p.id), 'quantity': qty}], **extra}
        return self.client.post('/api/v1/sales-orders/', body, format='json')

    def test_more_than_stock_rejected_at_create(self):
        res = self.post_order(51)   # only 50 in stock
        self.assertEqual(res.status_code, 400)
        self.assertIn('Not enough stock', str(res.data))
        # 2 cartons = 48 pcs fits; a third carton would not
        res = self.post_order(3, items=[{'product_id': str(self.p.id), 'quantity': 3, 'unit_type': 'carton'}])
        self.assertEqual(res.status_code, 400)

    def test_wholesale_minimum_order(self):
        self.p.wholesale_moq = D('12')
        self.p.save()
        res = self.post_order(10)   # wholesale customer, only 10 pcs
        self.assertEqual(res.status_code, 400)
        self.assertIn('at least 12', str(res.data))
        # two lines of the same product add up: 1 pack (6) + 6 pcs = 12
        res = self.post_order(0, items=[
            {'product_id': str(self.p.id), 'quantity': 1, 'unit_type': 'pack'},
            {'product_id': str(self.p.id), 'quantity': 6},
        ])
        self.assertEqual(res.status_code, 201, res.data)
        # retail customers have no minimum
        retail = make_customer('C2', type='retail', phone='01800000001')
        res = self.client.post('/api/v1/sales-orders/', {
            'customer_id': str(retail.id), 'warehouse_id': str(self.wh.id),
            'items': [{'product_id': str(self.p.id), 'quantity': 1}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)

    def test_zero_quantity_rejected(self):
        res = self.post_order(0)
        self.assertEqual(res.status_code, 400)

    def test_payment_at_create(self):
        res = self.post_order(10, payment={'amount': '100', 'method': 'cash'})
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(D(res.data['amount_paid']), D('100'))
        self.assertEqual(D(res.data['balance']), D('110'))   # 210 total
        self.assertEqual(res.data['payment_status'], 'partial')

    def test_payment_over_total_rolls_back_order(self):
        from apps.commerce.sales.models import SalesOrder
        res = self.post_order(10, payment={'amount': '999', 'method': 'cash'})
        self.assertEqual(res.status_code, 400)
        self.assertFalse(SalesOrder.objects.exists())

    def test_overpayment_rejected(self):
        order = self.create()
        res = self.client.post(f"/api/v1/sales-orders/{order['id']}/make-payment/", {'amount': '500', 'method': 'cash'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_credit_limit(self):
        self.customer.credit_limit = 100
        self.customer.save()
        order = self.create()
        res = self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.stock(), D('50'))

    def test_paid_order_needs_no_credit(self):
        # limit 100, order 210: paying it all (or down to the limit) lets it through
        self.customer.credit_limit = 100
        self.customer.save()
        paid = self.post_order(10, payment={'amount': '210', 'method': 'cash'}).data
        res = self.client.post(f"/api/v1/sales-orders/{paid['id']}/confirm/")
        self.assertEqual(res.status_code, 200, res.data)
        part = self.post_order(10, payment={'amount': '110', 'method': 'cash'}).data   # leaves 100 = limit
        self.assertEqual(self.client.post(f"/api/v1/sales-orders/{part['id']}/confirm/").status_code, 200)
        short = self.post_order(10, payment={'amount': '100', 'method': 'cash'}).data  # leaves 110 > limit
        self.assertEqual(self.client.post(f"/api/v1/sales-orders/{short['id']}/confirm/").status_code, 400)

    def test_new_customer_paying_in_full_can_buy_without_credit(self):
        # added automatically from a phone number, no credit limit: a fully paid order still goes through
        def order():
            res = self.client.post('/api/v1/sales-orders/', {
                'customer': {'phone': '01900000077', 'name': 'Walk Buyer'}, 'warehouse_id': str(self.wh.id),
                'items': [{'product_id': str(self.p.id), 'quantity': 2}]}, format='json')
            self.assertEqual(res.status_code, 201, res.data)
            return res.data

        paid = order()
        self.client.post(f"/api/v1/sales-orders/{paid['id']}/make-payment/",
                         {'amount': paid['total_amount'], 'method': 'cash'}, format='json')
        res = self.client.post(f"/api/v1/sales-orders/{paid['id']}/confirm/")
        self.assertEqual(res.status_code, 200, res.data)
        unpaid = order()
        res = self.client.post(f"/api/v1/sales-orders/{unpaid['id']}/confirm/")
        self.assertEqual(res.status_code, 400)
        self.assertIn('must pay in full', str(res.data))

    def test_return_credit_and_ledger(self):
        order = self.create()
        self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        item_id = order['items'][0]['id']
        res = self.client.post(f"/api/v1/sales-orders/{order['id']}/returns/", {
            'items': [{'item_id': item_id, 'quantity': 4}], 'refund_method': 'credit',
            'returned_at': timezone.now().isoformat()}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(D(res.data['total_amount']), D('84'))   # 4 × 21 (20 + 5% tax)
        self.assertEqual(self.stock(), D('44'))
        self.customer.refresh_from_db()
        self.assertEqual(self.customer.ledger_balance, D('126'))
        types = list(CustomerLedger.objects.filter(customer=self.customer).order_by('created_at').values_list('entry_type', flat=True))
        self.assertEqual(types, ['sale', 'return'])

    def make_return(self, order, **extra):
        body = {'items': [{'item_id': order['items'][0]['id'], 'quantity': 2}], 'refund_method': 'credit',
                'returned_at': timezone.now().isoformat(), **extra}
        body = {k: v for k, v in body.items() if v is not None}
        return self.client.post(f"/api/v1/sales-orders/{order['id']}/returns/", body, format='json')

    def test_return_needs_date_and_time(self):
        order = self.create()
        self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        res = self.make_return(order, returned_at=None)                  # mandatory
        self.assertEqual(res.status_code, 400)
        self.assertIn('returned_at', res.data['error'])
        future = (timezone.now() + timedelta(days=1)).isoformat()
        res = self.make_return(order, returned_at=future)
        self.assertEqual(res.status_code, 400)
        self.assertIn('future', str(res.data))
        before_sale = (timezone.now() - timedelta(days=30)).isoformat()
        res = self.make_return(order, returned_at=before_sale)
        self.assertEqual(res.status_code, 400)
        self.assertIn('before the sale', str(res.data))
        when = timezone.now()                                            # after the sale, so allowed
        res = self.make_return(order, returned_at=when.isoformat())
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['return_type'], 'market_return')       # the default kind
        self.assertEqual(parse_datetime(res.data['returned_at']), when)

    def test_damaged_and_expired_goods_do_not_go_back_to_stock(self):
        order = self.create()
        self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        before = self.stock()
        res = self.make_return(order, return_type='damaged', restock=True)   # asking for it changes nothing
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual((res.data['return_type'], res.data['restocked']), ('damaged', False))
        self.assertEqual(self.stock(), before)
        res = self.make_return(order, return_type='exchange')               # an exchange of good goods restocks
        self.assertEqual((res.status_code, res.data['restocked']), (201, True))
        self.assertEqual(self.stock(), before + 2)
        self.assertEqual(self.make_return(order, return_type='nonsense').status_code, 400)

    def test_return_register_filters_by_type_and_day(self):
        order = self.create()
        self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        self.make_return(order, return_type='expired')
        self.make_return(order, return_type='market_return')
        types = lambda **q: sorted(r['return_type'] for r in self.client.get('/api/v1/sales-returns/', q).data['results'])
        self.assertEqual(types(), ['expired', 'market_return'])
        self.assertEqual(types(return_type='expired'), ['expired'])
        today = str(timezone.localdate())
        self.assertEqual(len(types(date_from=today, date_to=today)), 2)
        self.assertEqual(types(date_from='2000-01-01', date_to='2000-01-02'), [])

    def test_invoice(self):
        order = self.create()
        res = self.client.get(f"/api/v1/sales-orders/{order['id']}/invoice/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data['invoice_number'], order['order_number'])

    def test_cash_memo_shows_the_dues_as_they_were_at_the_sale(self):
        from common.tenancy import current_organization
        org = current_organization()
        org.memo = {'top_line': 'বিসমিল্লাহির রাহমানির রাহিম', 'proprietor': 'প্রোঃ মোঃ শহিদুল ইসলাম', 'language': 'bn'}
        org.save()
        self.wh.address = 'পুরাতন বাজার, উল্লাপাড়া'
        self.wh.save()
        first = self.create(qty=10)                                   # 210 owed before the memo's sale
        self.client.post(f"/api/v1/sales-orders/{first['id']}/confirm/")
        order = self.create(qty=5)                                    # 105
        self.client.post(f"/api/v1/sales-orders/{order['id']}/confirm/")
        self.client.post(f"/api/v1/sales-orders/{order['id']}/make-payment/", {'amount': '100', 'method': 'cash'},
                         format='json')
        # a later payment on the older order doesn't change this memo
        self.client.post(f"/api/v1/sales-orders/{first['id']}/make-payment/", {'amount': '50', 'method': 'cash'},
                         format='json')
        memo = self.client.get(f"/api/v1/sales-orders/{order['id']}/invoice/").data
        self.assertEqual((memo['previous_due'], memo['grand_total'], memo['due_after']),
                         (D('210'), D('315'), D('215')))
        self.assertEqual(memo['memo']['top_line'], 'বিসমিল্লাহির রাহমানির রাহিম')
        self.assertEqual(memo['memo']['address'], 'পুরাতন বাজার, উল্লাপাড়া')
        self.assertEqual(memo['memo']['shop_name'], org.name)          # not set: the company name
        self.assertEqual(memo['memo']['language'], 'bn')


class AutoCustomerTests(TestCase):
    """Unknown phone on a sales order → customer created automatically; known phone → reused."""

    def setUp(self):
        self.seller = make_user('sell@test.com', role='sales')
        self.client = api(self.seller)
        self.wh = make_warehouse()
        self.p = make_product()
        add_stock(self.p, self.wh, 100)

    def order(self, customer=None, pay=True, **extra):
        """A draft sales order of 2 pieces (৳50) for `customer`, paid in cash when `pay`."""
        body = {'warehouse_id': str(self.wh.id), 'items': [{'product_id': str(self.p.id), 'quantity': 2}], **extra}
        if customer is not None:
            body['customer'] = customer
        if pay:
            body['payment'] = {'amount': '50', 'method': 'cash'}
        return self.client.post('/api/v1/sales-orders/', body, format='json')

    def confirm(self, res):
        return self.client.post(f"/api/v1/sales-orders/{res.data['id']}/confirm/")

    def test_phone_formats_are_the_same_number(self):
        from common.phone import normalize_phone
        for raw in ('01712345678', '+880 1712-345678', '8801712345678', '1712345678'):
            self.assertEqual(normalize_phone(raw), '01712345678')

    def test_new_phone_creates_customer_then_reuses_it(self):
        from apps.commerce.sales.models import Customer
        res = self.order({'phone': '+880 1712-345678', 'name': 'Karim Mia'})
        self.assertEqual(res.status_code, 201, res.data)
        customer = Customer.objects.get(phone_normalized='01712345678')
        self.assertTrue(customer.auto_created)
        self.assertTrue(customer.customer_code.startswith('CUS-'))
        self.assertEqual(str(res.data['customer']), str(customer.id))

        res = self.order({'phone': '01712345678'})
        self.assertEqual(str(res.data['customer']), str(customer.id))
        self.assertEqual(Customer.objects.filter(phone_normalized='01712345678').count(), 1)

    def test_found_by_email(self):
        existing = make_customer('E1', phone='01811111111')
        existing.email = 'buyer@test.com'
        existing.save()
        res = self.order({'email': 'BUYER@test.com'})
        self.assertEqual(str(res.data['customer']), str(existing.id))

    def test_new_customer_must_pay_in_full_until_credit_limit_set(self):
        from apps.commerce.sales.models import Customer
        res = self.order({'phone': '01900000099', 'name': 'New'}, pay=False)
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(self.confirm(res).status_code, 400)          # on due, with no credit limit yet

        paid = self.order({'phone': '01900000099'})
        self.assertEqual(self.confirm(paid).status_code, 200)          # paid in full is fine
        customer = Customer.objects.get(phone_normalized='01900000099')
        customer.credit_limit = 1000
        customer.save()
        res = self.order({'phone': '01900000099'}, pay=False)
        self.assertEqual(self.confirm(res).status_code, 200)
        customer.refresh_from_db()
        self.assertEqual(customer.ledger_balance, D('50'))

    def test_sales_order_with_customer_phone(self):
        res = self.client.post('/api/v1/sales-orders/', {
            'warehouse_id': str(self.wh.id), 'customer': {'phone': '01555555555', 'name': 'Shop X', 'type': 'wholesale'},
            'items': [{'product_id': str(self.p.id), 'quantity': 1}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['order_type'], 'wholesale')

    def test_customer_id_or_customer_not_both(self):
        c = make_customer()
        res = self.order({'phone': '01712345678'}, customer_id=str(c.id))
        self.assertEqual(res.status_code, 400)

    def test_lookup_and_duplicate_phone_rejected(self):
        c = make_customer('L1', phone='01722222222')
        res = self.client.get('/api/v1/customers/lookup/?phone=+8801722222222')
        self.assertTrue(res.data['found'])
        self.assertEqual(res.data['customer']['id'], str(c.id))
        self.assertFalse(self.client.get('/api/v1/customers/lookup/?phone=01799999999').data['found'])
        res = self.client.post('/api/v1/customers/', {'name': 'Dup', 'phone': '017-2222-2222', 'type': 'retail'}, format='json')
        self.assertEqual(res.status_code, 400)

    def test_portal_signup_links_existing_customer(self):
        self.order({'phone': '01733333333', 'name': 'Walk Buyer'})
        res = api().post('/api/v1/auth/register/', {
            'first_name': 'Walk', 'email': 'walk@test.com', 'phone': '01733333333', 'password': 'Strong-pass-123'},
            format='json')
        self.assertEqual(res.status_code, 201, res.data)
        from apps.commerce.sales.models import Customer
        customer = Customer.objects.get(phone_normalized='01733333333')
        self.assertEqual(customer.user.email, 'walk@test.com')
        self.assertEqual(customer.sales_orders.count(), 1)   # sees the earlier purchase
