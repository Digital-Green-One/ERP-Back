"""Selling: sales orders and customers."""
from .engine import ID, QUERY, Tool


TOOLS = (
    Tool('list_sales_orders', 'Search sales orders by order number, customer name or phone.',
         '/sales-orders/', (QUERY,), paged=True),
    Tool('get_sales_order', 'One sales order in full: items, totals, payments, balance due.',
         '/sales-orders/{order_id}/', (ID('order_id', 'Order id from list_sales_orders', required=True),)),
    Tool('search_customers', 'Search customers by code, name, phone or email.', '/customers/', (QUERY,), paged=True),
    Tool('get_customer_statement', "A customer's statement: every due and payment with the running balance.",
         '/customers/{customer_id}/statement/', (ID('customer_id', 'Customer id from search_customers', required=True),)),
)
