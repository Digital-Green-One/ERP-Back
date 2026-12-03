"""Due collection: who owes money and the money received against old due."""
from decimal import Decimal, InvalidOperation

from .engine import ID, MAX_ROWS, METHODS, P, QUERY, Tool


def _customer_dues(gateway, args, ctx):
    """Dues list plus the TOTAL of all customers (the list shown is trimmed, the total must not be)."""
    rows = gateway.get('/collections/customer-dues/', {'type': args.get('customer_type')})
    rows = rows if isinstance(rows, list) else []

    def amount(row) -> Decimal:
        try:
            return Decimal(str(row.get('total_due') or 0))
        except InvalidOperation:
            return Decimal(0)

    return {'customers_with_due': len(rows), 'total_due': str(sum((amount(r) for r in rows), Decimal(0))),
            'showing': min(len(rows), MAX_ROWS), 'has_more': len(rows) > MAX_ROWS, 'customers': rows[:MAX_ROWS]}


TOOLS = (
    Tool('get_customer_dues', 'Customers who still owe money, biggest due first, with the total due of all of them. '
                              'Use get_customer_due_orders for one customer\'s unpaid orders.',
         '/collections/customer-dues/', (P('customer_type', 'Narrow to one customer type, e.g. retail or wholesale',
                                           api='type'),), run=_customer_dues),
    Tool("get_customer_due_orders", "One customer's unpaid orders, order by order, with products and balance.",
         '/collections/due-orders/', (ID('customer_id', 'Customer id from search_customers', api='customer', required=True),)),
    Tool('list_collections', 'Collections recorded (COL-0001 …): money received against old due, one per payment. '
                             'Search by number, customer name or phone.',
         '/collections/', (QUERY, ID('customer_id', 'Only this customer', api='customer'),
                           P('method', f"Payment method: {METHODS}"),
                           P('date', 'One day, YYYY-MM-DD'),
                           P('today', 'true = only today', api='today')), paged=True),
    Tool('get_collections_today', "Today's collections in total, by method and by collector.",
         '/collections/today-summary/'),
)
