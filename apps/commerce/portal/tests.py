from django.test import TestCase

from apps.core.identity.models import User
from apps.commerce.sales.services import SalesService
from common.testing import api, make_user, make_warehouse, make_product, add_stock, make_customer


class CustomerPortalTests(TestCase):

    def setUp(self):
        self.staff = make_user('s@test.com', role='sales')
        self.wh = make_warehouse()
        self.p = make_product()
        add_stock(self.p, self.wh, 10)
        api().post('/api/v1/auth/register/', {
            'first_name': 'Me', 'email': 'me@test.com', 'phone': '1', 'password': 'Strong-pass-123'}, format='json')
        self.me = User.objects.get(email='me@test.com')
        other = make_customer('OTHER')
        SalesService.create_order(other.id, self.wh.id, [{'product_id': self.p.id, 'quantity': 1}], self.staff)

    def test_place_and_see_only_own_orders_without_costs(self):
        client = api(self.me)
        res = client.post('/api/v1/portal/customer/orders/', {
            'warehouse_id': str(self.wh.id),
            'items': [{'product_id': str(self.p.id), 'quantity': 2, 'unit_price': '0.01'}]}, format='json')
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['total_amount'], '50.00')        # price override ignored
        self.assertNotIn('profit', res.data)
        self.assertNotIn('cost_price', res.data['items'][0])
        listing = client.get('/api/v1/portal/customer/orders/').data
        self.assertEqual(listing['count'], 1)
        self.assertNotIn('total_cost', listing['results'][0])
        self.assertEqual(client.post(f"/api/v1/portal/customer/orders/{res.data['id']}/cancel/").status_code, 200)

    def test_catalog_shows_customer_price(self):
        res = api(self.me).get('/api/v1/portal/customer/catalog/')
        self.assertEqual(res.status_code, 200)
        row = res.data['results'][0]
        self.assertEqual(row['your_price'], '25.00')
        self.assertNotIn('cost_price', row)

    def test_profile_phone_change_is_checked_without_naming_the_owner(self):
        client = api(self.me)
        taken = make_customer('TAKEN', phone='01711112222')
        res = client.patch('/api/v1/portal/customer/profile/', {'phone': '01711112222'}, format='json')
        self.assertEqual(res.status_code, 400)
        self.assertNotIn(taken.name, str(res.data))
        res = client.patch('/api/v1/portal/customer/profile/', {'phone': '01799998888', 'address': 'Road 1'}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(res.data['address'], 'Road 1')
