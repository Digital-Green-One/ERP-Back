from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import LowStockAlert, Inventory, InventoryLedger, MonthlyStockClosing


class InventorySerializer(ModelSerializer):
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)
    is_low_stock = serializers.BooleanField(read_only=True)

    class Meta:
        model = Inventory
        fields = [
            'id', 'product', 'product_sku', 'product_name',
            'warehouse', 'warehouse_name', 'quantity',
            'min_stock_level', 'max_stock_level', 'is_low_stock',
        ]
        # the (product, warehouse) check is in validate() below, with a message that says what to do instead
        validators = []

    def validate(self, attrs):
        product, warehouse = attrs.get('product'), attrs.get('warehouse')
        if self.instance is None and product and warehouse and \
                Inventory.objects.filter(product=product, warehouse=warehouse).exists():
            raise serializers.ValidationError(
                f"{product.sku} already has a stock record in {warehouse.name}. "
                "Change its stock with a stock adjustment or a transfer."
            )
        return attrs

    def get_fields(self):
        fields = super().get_fields()
        # Quantity can only be set when the record is created (opening stock).
        # After that use stock adjustments, transfers, purchases, sales, production.
        if self.instance is not None:
            fields['quantity'].read_only = True
            fields['product'].read_only = True
            fields['warehouse'].read_only = True
        return fields

    def validate_quantity(self, value):
        if value < 0:
            raise serializers.ValidationError('Opening quantity cannot be negative.')
        return value


class LowStockAlertSerializer(ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)

    class Meta:
        model = LowStockAlert
        fields = [
            'id', 'product', 'product_sku', 'product_name',
            'warehouse', 'warehouse_name',
            'current_quantity', 'threshold', 'is_resolved', 'created_at',
        ]


class InventoryLedgerSerializer(ModelSerializer):
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)
    warehouse_code = serializers.CharField(source='warehouse.code', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)
    movement_type_display = serializers.CharField(source='get_movement_type_display', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)

    class Meta:
        model = InventoryLedger
        fields = [
            'id', 'created_at', 'product', 'product_sku', 'product_name',
            'warehouse', 'warehouse_code', 'movement_type', 'quantity',
            'balance_after', 'unit_cost', 'avg_cost_after', 'reference', 'notes',
            'created_by', 'created_by_name', 'movement_type_display', 'warehouse_name',
        ]


class MonthlyStockClosingSerializer(ModelSerializer):
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)
    warehouse_code = serializers.CharField(source='warehouse.code', read_only=True)

    class Meta:
        model = MonthlyStockClosing
        fields = [
            'id', 'month', 'product', 'product_sku', 'product_name',
            'warehouse', 'warehouse_code', 'opening_qty', 'in_qty', 'out_qty',
            'closing_qty', 'breakdown', 'average_cost', 'closing_value', 'created_at',
        ]
