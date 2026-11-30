from django.db import transaction
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from common.pagination import StandardPagination
from common.permissions import ANY_EMPLOYEE
from ..filters import InventoryLedgerFilter
from ..models import LowStockAlert, Inventory, InventoryLedger, MonthlyStockClosing
from ..serializers import (
    LowStockAlertSerializer, InventorySerializer, InventoryLedgerSerializer, MonthlyStockClosingSerializer,
)
from ..services import InventoryService


STOCK_ACCESS = {'read': [ANY_EMPLOYEE], 'write': ['warehouse']}


class InventoryViewSet(viewsets.ModelViewSet):
    """
    Stock per warehouse. POST creates a record with opening stock (written to the ledger).
    Quantity is read-only afterwards — use stock adjustments / transfers.
    """
    queryset = Inventory.objects.select_related('product', 'warehouse').all()
    serializer_class = InventorySerializer
    filterset_fields = ['product', 'warehouse']
    search_fields = ['product__sku', 'product__name']
    pagination_class = StandardPagination
    permission_entity = 'products.inventory'
    role_access = STOCK_ACCESS

    @transaction.atomic
    def perform_create(self, serializer):
        opening = serializer.validated_data.pop('quantity', 0) or 0
        inv = serializer.save(quantity=0)
        if opening > 0:
            InventoryService.receive_at_cost(
                inv.product_id, inv.warehouse_id, opening, inv.product.cost_price,
                movement_type='opening', reference='OPENING', user=self.request.user,
            )
            inv.refresh_from_db()

    def perform_destroy(self, instance):
        if instance.quantity != 0:
            raise ValueError('Only empty inventory records can be deleted. Adjust the stock to 0 first.')
        instance.delete()


class InventoryLedgerViewSet(viewsets.ReadOnlyModelViewSet):
    """inventory_ledger: every stock in/out with running balance."""
    queryset = InventoryLedger.objects.select_related('product', 'warehouse', 'created_by').all()
    serializer_class = InventoryLedgerSerializer
    filterset_class = InventoryLedgerFilter
    search_fields = ['product__sku', 'product__name', 'reference']
    permission_entity = 'products.stock_ledger'
    role_access = {'read': ['warehouse', 'accountant', 'purchase', 'supervisor']}


class MonthlyStockClosingViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = MonthlyStockClosing.objects.select_related('product', 'warehouse').all()
    serializer_class = MonthlyStockClosingSerializer
    filterset_fields = ['month', 'product', 'warehouse']
    permission_entity = 'products.stock_closings'
    role_access = {'read': ['warehouse', 'accountant']}


class LowStockAlertViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = LowStockAlert.objects.select_related('product', 'warehouse').all()
    serializer_class = LowStockAlertSerializer
    filterset_fields = ['warehouse', 'is_resolved', 'product']
    pagination_class = StandardPagination
    permission_entity = 'products.low_stock'
    role_access = {'read': [ANY_EMPLOYEE], 'write': ['warehouse', 'purchase']}

    def get_queryset(self):
        qs = super().get_queryset()
        # Open alerts by default; ?is_resolved=true shows history
        if 'is_resolved' not in self.request.query_params:
            qs = qs.filter(is_resolved=False)
        return qs

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        alert = self.get_object()
        alert.is_resolved = True
        alert.save(update_fields=['is_resolved'])
        return Response({'status': 'resolved'})
