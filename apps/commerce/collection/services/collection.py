from django.db import transaction

from apps.scm.products.services import money
from apps.commerce.sales.models import SalesOrder, Customer
from apps.commerce.sales.services import LedgerService, SalesService
from common.sequences import next_number
from ..models import DailyCollection
from .base import OPEN_ORDER, ZERO


class CollectionService:

    @staticmethod
    def due_orders(customer):
        """The customer's orders that still have due, oldest first — the order a collection pays them in."""
        return SalesOrder.objects.filter(OPEN_ORDER, customer=customer).order_by('created_at', 'id')

    @staticmethod
    @transaction.atomic
    def record_collection(customer_id, amount, method, collector, sales_order_id=None,
                          reference='', notes='', source='field'):
        """
        Record a due collection.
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

        collection = DailyCollection.objects.create(
            collection_number=next_number('COL', DailyCollection, 'collection_number'),
            customer=customer,
            sales_order_id=sales_order_id,
            amount=amount,
            method=method,
            reference=reference,
            notes=notes,
            source=source,
            collector=collector,
        )

        remaining = amount
        allocations = []
        for order in orders:
            if remaining <= 0:
                break
            part = min(remaining, order.balance)
            SalesService.make_payment(
                order.id, part, method, collector, source='collection',
                reference=collection.collection_number, notes=notes,
            )
            allocations.append({'order_id': str(order.id), 'order_number': order.order_number, 'amount': str(part)})
            remaining -= part

        collection.allocations = allocations
        collection.save(update_fields=['allocations', 'updated_at'])
        return collection
