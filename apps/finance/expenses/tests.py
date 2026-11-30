from decimal import Decimal as D

from django.test import TestCase
from django.utils import timezone

from apps.finance.payments.models import MoneyAccount, Payment
from apps.scm.purchases.models import PurchaseOrder, Supplier
from common.testing import api, make_user, make_warehouse
from .models import ExpenseCategory


class ExpenseTests(TestCase):

    def setUp(self):
        self.shop = make_warehouse('SHOP')
        self.cash = MoneyAccount.objects.create(code='CASH', name='Shop cash', type='cash', warehouse=self.shop)
        self.rent = ExpenseCategory.objects.create(name='Rent')
        self.client = api(make_user('acc@test.com', role='accountant'))

    def spend(self, amount='150', method='cash', **extra):
        return self.client.post('/api/v1/expenses/', {
            'category': str(self.rent.id), 'amount': amount, 'method': method,
            'warehouse': str(self.shop.id), 'payee': 'Landlord', **extra}, format='json')

    def test_expense_is_paid_from_the_shop_drawer(self):
        res = self.spend()
        self.assertEqual(res.status_code, 201, res.data)
        self.assertEqual(res.data['money_account'], self.cash.id)
        payment = Payment.objects.get(reference=res.data['expense_number'])
        self.assertEqual((payment.type, payment.source, payment.amount), ('expense', 'expense', D('150')))

    def test_void_removes_the_payment_and_keeps_the_expense(self):
        expense = self.spend().data
        self.assertEqual(self.client.post(f"/api/v1/expenses/{expense['id']}/void/", {}, format='json').status_code,
                         400)                                                        # a reason is required
        res = self.client.post(f"/api/v1/expenses/{expense['id']}/void/", {'reason': 'typed twice'}, format='json')
        self.assertEqual((res.status_code, res.data['status']), (200, 'void'))
        self.assertFalse(Payment.objects.filter(type='expense').exists())
        self.assertEqual(self.client.post(f"/api/v1/expenses/{expense['id']}/void/", {'reason': 'again'},
                                          format='json').status_code, 400)

    def test_report_groups_posted_expenses(self):
        self.spend('100')
        self.spend('50', method='bank_transfer')
        void_me = self.spend('999').data
        self.client.post(f"/api/v1/expenses/{void_me['id']}/void/", {'reason': 'wrong'}, format='json')
        res = self.client.get('/api/v1/reports/expenses/', {'group_by': 'method'})
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(D(res.data['totals']['amount']), D('150'))
        self.assertEqual({r['method']: D(r['amount']) for r in res.data['rows']},
                         {'cash': D('100'), 'bank_transfer': D('50')})

    def test_daily_closing_takes_cash_expenses_unless_typed_or_switched_off(self):
        self.spend('120')
        self.spend('30', method='bank_transfer')                                     # not from the drawer
        today = str(timezone.localdate())
        close = lambda **extra: self.client.post('/api/v1/daily-closings/close-day/', {
            'date': today, 'warehouse_id': str(self.shop.id), 'cash_in_drawer': '0', **extra}, format='json')
        self.assertEqual(D(close().data['total_expenses']), D('120'))
        self.assertEqual(D(close(total_expenses='75').data['total_expenses']), D('75'))  # typed wins

        admin = api(make_user('admin@test.com', superuser=True))
        admin.patch('/api/v1/system/modules/expenses/', {'enabled': False}, format='json')
        self.assertEqual(D(close().data['total_expenses']), D('0'))
        self.assertEqual(self.spend().status_code, 403)                              # module off


    def make_po(self, status='ordered'):
        supplier, _ = Supplier.objects.get_or_create(supplier_code='S1', defaults={'company_name': 'Supplier', 'phone': '1'})
        return PurchaseOrder.objects.create(po_number='PO-0001', supplier=supplier, warehouse=self.shop, status=status)

    def test_expense_can_be_linked_to_a_purchase_order_or_not(self):
        po = self.make_po()
        plain = self.spend('100')
        self.assertEqual(plain.status_code, 201, plain.data)
        self.assertIsNone(plain.data['purchase_order'])                              # linking is optional
        linked = self.spend('40', purchase_order=str(po.id), payee='Truck')
        self.assertEqual(linked.status_code, 201, linked.data)
        self.assertEqual((linked.data['purchase_order'], linked.data['po_number']), (po.id, 'PO-0001'))
        res = self.client.get('/api/v1/expenses/', {'purchase_order': str(po.id)})
        self.assertEqual([e['id'] for e in res.data['results']], [linked.data['id']])
        # linking copies nothing: one payment per expense, none for the PO itself
        self.assertEqual(Payment.objects.filter(type='expense').count(), 2)
        self.assertFalse(Payment.objects.exclude(type='expense').exists())

    def test_cannot_link_to_a_draft_cancelled_or_unknown_order(self):
        import uuid
        for status in ('draft', 'cancelled'):
            PurchaseOrder.objects.all().delete()
            po = self.make_po(status)
            self.assertEqual(self.spend('10', purchase_order=str(po.id)).status_code, 400, status)
        self.assertEqual(self.spend('10', purchase_order=str(uuid.uuid4())).status_code, 400)
