"""Inventory: products, stock levels, low-stock alerts and warehouses."""
from .engine import ID, QUERY, Tool


TOOLS = (
    Tool('search_products', 'Search products by SKU, name or barcode. Leave query empty to list products.',
         '/products/', (QUERY,), paged=True),
    Tool('get_stock_levels', 'Current stock per product per warehouse. `query` matches product SKU or name.',
         '/inventory/', (QUERY, ID('warehouse_id', 'Only this warehouse', api='warehouse')), paged=True),
    Tool('get_low_stock_alerts', 'Unresolved low-stock alerts: products at or below their reorder level.',
         '/low-stock-alerts/', (ID('warehouse_id', 'Only this warehouse', api='warehouse'),),
         fixed=(('is_resolved', 'false'),)),
    Tool('list_warehouses', 'List warehouses and shops (use their ids to filter other tools).',
         '/warehouses/', paged=True),
)
