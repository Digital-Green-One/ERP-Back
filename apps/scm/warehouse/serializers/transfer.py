from decimal import Decimal

from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import StockTransfer, StockTransferItem


class StockTransferItemSerializer(ModelSerializer):
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)

    class Meta:
        model = StockTransferItem
        fields = ['id', 'product', 'product_sku', 'product_name', 'quantity']


class StockTransferSerializer(ModelSerializer):
    items = StockTransferItemSerializer(many=True, read_only=True)
    from_warehouse_name = serializers.CharField(source='from_warehouse.name', read_only=True)
    to_warehouse_name = serializers.CharField(source='to_warehouse.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)
    dispatched_by_name = serializers.CharField(source='dispatched_by.full_name', read_only=True, default=None)
    received_by_name = serializers.CharField(source='received_by.full_name', read_only=True, default=None)

    class Meta:
        model = StockTransfer
        fields = [
            'id', 'transfer_number', 'from_warehouse', 'from_warehouse_name',
            'to_warehouse', 'to_warehouse_name', 'status', 'notes', 'items',
            'created_by', 'created_by_name', 'dispatched_by', 'dispatched_by_name', 'dispatched_at',
            'received_by', 'received_by_name', 'received_at',
            'created_at',
        ]


class TransferLineSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=15, decimal_places=3, min_value=Decimal('0.001'))


class StockTransferCreateSerializer(serializers.Serializer):
    from_warehouse_id = serializers.UUIDField()
    to_warehouse_id = serializers.UUIDField()
    notes = serializers.CharField(required=False, default='', allow_blank=True)
    items = TransferLineSerializer(many=True)
    dispatch_now = serializers.BooleanField(default=False)
