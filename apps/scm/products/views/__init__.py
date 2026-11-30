from .base import CATALOG_ACCESS
from .category import CategoryViewSet
from .product import ProductViewSet
from .inventory import (
    InventoryLedgerViewSet, InventoryViewSet, LowStockAlertViewSet, MonthlyStockClosingViewSet, STOCK_ACCESS,
)
