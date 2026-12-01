"""
Due collection: a customer pays old due, and one amount is spread over their unpaid orders.

A collection has no table of its own. It is the group of Payments (source 'collection') that share one
slip number such as COL-0001, kept in the payments' `reference`. So the money, the customer ledger and the
books are the ordinary payment records, and the list of collections is those payments grouped by number.
"""
from django.db import transaction
from django.db.models import Count, Min, Q, Sum
from django.utils import timezone
from rest_framework import serializers

from apps.core.accounts.models import User
from apps.finance.payments.models import Payment
from apps.scm.products.services import money
from apps.commerce.sales.models import SalesOrder, Customer
from apps.commerce.sales.services import LedgerService, SalesService
from common.sequences import next_named_number
from .base import OPEN_ORDER, ZERO

# The collector's own reference (a bKash TrxID, a cheque number) has no column: the payment's `reference`
# holds the slip number, so it is written as the first line of the payment's notes.
REF_PREFIX = 'Ref: '
# what makes a collection's payments one group (all of them are the same for every payment of a collection)
GROUP_BY = ('reference', 'date', 'method', 'created_by', 'sales_order__customer', 'notes')


def pack_notes(reference, notes):
    reference = ' '.join((reference or '').split())
    return f"{REF_PREFIX}{reference}\n{notes}".rstrip() if reference else notes


def unpack_notes(text):
    """The collector's reference and the notes, from what pack_notes wrote."""
    if text.startswith(REF_PREFIX):
        first, _, rest = text.partition('\n')
        return first[len(REF_PREFIX):], rest
    return '', text


class CollectionService:

    @staticmethod
    def due_orders(customer):
        """The customer's orders that still have due, oldest first — the order a collection pays them in."""
        return SalesOrder.objects.filter(OPEN_ORDER, customer=customer).order_by('created_at', 'id')

    @staticmethod
    def payments():
        """Every payment that was taken by a collection."""
        return Payment.objects.filter(source='collection', type='receive_from_customer')

    @staticmethod
    def next_number():
        return next_named_number(
            'COL', 'collection.number', lambda: CollectionService.payments().values_list('reference', flat=True).iterator())

    @staticmethod
    @transaction.atomic
    def record_collection(customer_id, amount, method, collector, sales_order_id=None, reference='', notes=''):
        """
        Record a due collection and return its number (COL-0001).
        With sales_order_id → applied to that order; otherwise to the oldest unpaid orders first (FIFO).
        Every part is a real Payment (with the real method) and a customer-ledger credit.
        """
        customer = Customer.objects.get(id=customer_id)
        amount = money(amount)
        if amount <= 0:
            raise ValueError('Collection amount must be greater than zero.')

        # lock order: the orders (sorted), then the customer, then the collection number
        due = CollectionService.due_orders(customer)
        if sales_order_id:
            due = due.filter(id=sales_order_id)
        list(SalesOrder.objects.select_for_update().filter(id__in=due.values('id'))
             .order_by('id').values_list('id', flat=True))
        LedgerService.lock(customer.id)

        if sales_order_id:
            orders = list(CollectionService.due_orders(customer).filter(id=sales_order_id))
            if not orders:
                raise ValueError(
                    f"Sales order '{sales_order_id}' does not exist, does not belong to this "
                    f"customer, or has no due."
                )
        else:
            orders = list(CollectionService.due_orders(customer))
        outstanding = sum((o.balance for o in orders), ZERO)
        if amount > outstanding:
            raise ValueError(f"Amount {amount} is more than the due ({outstanding}).")

        number = CollectionService.next_number()
        packed = pack_notes(reference, notes)
        remaining = amount
        for order in orders:
            if remaining <= 0:
                break
            part = min(remaining, order.balance)
            SalesService.make_payment(order.id, part, method, collector, source='collection',
                                      reference=number, notes=packed)
            remaining -= part
        return number

    # ── reading ──

    @staticmethod
    def filtered(params):
        """The collection payments narrowed by the list filters (customer, method, date, collector, today, search)."""
        qs = CollectionService.payments()
        if params.get('customer'):
            qs = qs.filter(sales_order__customer_id=params['customer'])
        if params.get('method'):
            qs = qs.filter(method=params['method'])
        if params.get('date'):
            qs = qs.filter(date=params['date'])
        if params.get('collector'):
            qs = qs.filter(created_by_id=params['collector'])
        if params.get('today') == 'true':
            qs = qs.filter(date=timezone.localdate())
        if params.get('search'):
            term = params['search']
            qs = qs.filter(Q(reference__icontains=term) | Q(sales_order__customer__name__icontains=term)
                           | Q(sales_order__customer__phone__icontains=term))
        return qs

    @staticmethod
    def grouped(payments):
        """One row per collection, newest first (a values() queryset, so it can be paged)."""
        return (payments.order_by().values(*GROUP_BY)
                .annotate(amount=Sum('amount'), first_at=Min('created_at'))
                .order_by('-date', '-first_at', '-reference'))

    @staticmethod
    def present(rows):
        """Collections as the API shows them, from rows of grouped()."""
        rows = list(rows)
        parts = {}
        for p in (CollectionService.payments().filter(reference__in=[r['reference'] for r in rows])
                  .select_related('sales_order').order_by('created_at', 'id')):
            parts.setdefault(p.reference, []).append(p)
        customers = {c.id: c for c in Customer.objects.filter(
            id__in={r['sales_order__customer'] for r in rows if r['sales_order__customer']})}
        users = {u.id: u for u in User.objects.filter(id__in={r['created_by'] for r in rows if r['created_by']})}
        stamp = serializers.DateTimeField()
        money_text = serializers.DecimalField(max_digits=15, decimal_places=2)   # "3000.00", like every other amount

        result = []
        for r in rows:
            mine = parts.get(r['reference'], [])
            ref, notes = unpack_notes(r['notes'])
            customer, user = customers.get(r['sales_order__customer']), users.get(r['created_by'])
            only = mine[0].sales_order if len(mine) == 1 else None       # the one order it paid, if it paid only one
            result.append({
                'id': r['reference'], 'collection_number': r['reference'], 'date': r['date'],
                'customer': r['sales_order__customer'], 'customer_name': customer.name if customer else '',
                'sales_order': only.id if only else None, 'order_number': only.order_number if only else '',
                'amount': money_text.to_representation(r['amount']), 'method': r['method'], 'reference': ref, 'notes': notes,
                'allocations': [{'order_id': str(p.sales_order_id), 'order_number': p.sales_order.order_number,
                                 'amount': str(p.amount)} for p in mine if p.sales_order_id],
                'collector': r['created_by'], 'collector_name': user.full_name if user else '',
                'created_at': stamp.to_representation(r['first_at']),
            })
        return result

    @staticmethod
    def get(number):
        rows = CollectionService.grouped(CollectionService.payments().filter(reference=number))
        found = CollectionService.present(rows)
        return found[0] if found else None

    @staticmethod
    def today_summary():
        todays = CollectionService.payments().filter(date=timezone.localdate()).order_by()
        count = Count('reference', distinct=True)
        summary = todays.aggregate(total_amount=Sum('amount'), total_entries=count)
        by_method = todays.values('method').annotate(total=Sum('amount'), count=count)
        by_collector = todays.values('created_by', 'created_by__first_name').annotate(total=Sum('amount'), count=count)
        return {
            'summary': summary,
            'by_method': list(by_method),
            'by_collector': [{'collector_id': r['created_by'], 'collector__first_name': r['created_by__first_name'],
                              'total': r['total'], 'count': r['count']} for r in by_collector],
        }
