"""Purchasing: purchase orders and suppliers (and creating a purchase order, an approved change)."""
from .engine import ID, P, QUERY, Tool


TOOLS = (
    Tool('list_purchase_orders', 'Search purchase orders.', '/purchase-orders/', (QUERY,), paged=True),
    Tool('get_purchase_order', 'One purchase order in full: items, received quantities, payments, balance.',
         '/purchase-orders/{po_id}/', (ID('po_id', 'Purchase order id from list_purchase_orders', required=True),)),
    Tool('search_suppliers', 'Search suppliers.', '/suppliers/', (QUERY,), paged=True),
    Tool('create_purchase_order', 'Create a purchase order for a supplier. The user must approve it first. Look up the '
                                  'ids with the search tools; never guess them.',
         '/purchase-orders/', (
             ID('supplier_id', 'Supplier id from search_suppliers', required=True),
             ID('warehouse_id', 'Receiving warehouse id from list_warehouses', required=True),
             P('items', 'Lines to order', type='array', required=True, schema={
                 'type': 'array', 'minItems': 1,
                 'items': {'type': 'object', 'required': ['product_id', 'quantity', 'unit_cost'], 'properties': {
                     'product_id': {'type': 'string', 'description': 'Product id from search_products'},
                     'quantity': {'type': 'number', 'description': 'Quantity, more than 0'},
                     'unit_cost': {'type': 'string', 'description': "Unit cost as a decimal string, e.g. '350.00'"}}}}),
             P('notes', 'Notes'),
             P('expected_date', 'Expected delivery, YYYY-MM-DD'),
         ), method='POST'),
)
