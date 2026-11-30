from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import StockAdjustment, StockAdjustmentItem


class StockAdjustmentItemSerializer(ModelSerializer):
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)

    class Meta:
        model = StockAdjustmentItem
        fields = [
            'id', 'product', 'product_sku', 'product_name', 'system_quantity',
            'new_quantity', 'difference', 'unit_cost', 'value_difference',
        ]


class StockAdjustmentSerializer(ModelSerializer):
    items = StockAdjustmentItemSerializer(many=True, read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)
    reason_display = serializers.CharField(source='get_reason_display', read_only=True)

    class Meta:
        model = StockAdjustment
        fields = [
            'id', 'adjustment_number', 'adjusted_at', 'warehouse', 'warehouse_name', 'reason', 'reason_display',
            'notes', 'items', 'created_by', 'created_by_name', 'created_at',
        ]


class AdjustmentLineSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()
    counted_quantity = serializers.DecimalField(max_digits=15, decimal_places=3, required=False, allow_null=True)
    quantity_change = serializers.DecimalField(max_digits=15, decimal_places=3, required=False, allow_null=True)
    note = serializers.CharField(required=False, default='', allow_blank=True)


class StockAdjustmentCreateSerializer(serializers.Serializer):
    adjusted_at = serializers.DateTimeField(help_text='When it happened: date AND time (mandatory)')
    warehouse_id = serializers.UUIDField()
    reason = serializers.ChoiceField(choices=StockAdjustment.REASON_CHOICES)
    notes = serializers.CharField(required=False, default='', allow_blank=True)
    items = AdjustmentLineSerializer(many=True)
