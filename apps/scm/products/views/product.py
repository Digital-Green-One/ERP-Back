from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from common.pagination import StandardPagination
from ..models import Product, Inventory, InventoryLedger
from ..serializers import (
    ProductSerializer, InventorySerializer, InventoryLedgerSerializer, ProductPriceSerializer,
)
from ..services import PricingService
from .base import CATALOG_ACCESS


class ProductViewSet(viewsets.ModelViewSet):
    queryset = Product.objects.select_related('category').prefetch_related('inventory_records').all()
    serializer_class = ProductSerializer
    filterset_fields = ['type', 'category', 'is_active']
    search_fields = ['sku', 'name', 'barcode', 'pack_barcode', 'carton_barcode']
    pagination_class = StandardPagination
    permission_entity = 'products.products'
    role_access = CATALOG_ACCESS

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    def perform_destroy(self, instance):
        # Products are referenced by orders and the ledger: deactivate instead of delete
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])

    @action(detail=True, methods=['get'])
    def stock(self, request, pk=None):
        """View stock of this product across all warehouses."""
        product = self.get_object()
        inventory = Inventory.objects.filter(product=product).select_related('warehouse')
        return Response(InventorySerializer(inventory, many=True).data)

    @action(detail=True, methods=['get'])
    def prices(self, request, pk=None):
        """Selling-price history, newest first. Exactly one row is active (the price in use now)."""
        product = self.get_object()
        rows = product.prices.select_related('changed_by')
        return Response(ProductPriceSerializer(rows, many=True).data)

    @action(detail=True, methods=['get'])
    def ledger(self, request, pk=None):
        """Every stock movement of this product."""
        product = self.get_object()
        entries = InventoryLedger.objects.filter(product=product).select_related('warehouse', 'product', 'created_by')
        page = self.paginate_queryset(entries)
        return self.get_paginated_response(InventoryLedgerSerializer(page, many=True).data)

    @action(detail=True, methods=['get'])
    def pricing(self, request, pk=None):
        """Price tiers: ?quantity=10&customer_type=retail"""
        product = self.get_object()
        quantity = int(request.query_params.get('quantity', 1))
        customer_type = request.query_params.get('customer_type', 'retail')
        return Response(PricingService.calculate_price(product, quantity, customer_type))
