"""
Self-service APIs for customer and vendor logins.
Every query is limited to the logged-in user's own customer / supplier record.
"""

from .customer import (
    CUSTOMER, CustomerCatalogView, CustomerLedgerView, CustomerOrderViewSet, CustomerPaymentsView,
    CustomerProfileView, CustomerStatementView, CustomerWarehousesView, hide_costs,
)
from .vendor import (
    VENDOR, VendorPaymentsView, VendorProfileView, VendorPurchaseOrderViewSet, VendorStatementView,
)
