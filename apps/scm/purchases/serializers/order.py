from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import PurchaseOrder, PurchaseOrderItem, GoodsReceipt, GoodsReceiptItem


class PurchaseOrderItemSerializer(ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    pending_quantity = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)

    class Meta:
        model = PurchaseOrderItem
        fields = [
            'id', 'product', 'product_sku', 'product_name', 'quantity', 'unit_cost', 'total',
            'received_quantity', 'returned_quantity', 'pending_quantity',
        ]


class PurchaseOrderSerializer(ModelSerializer):
    items = PurchaseOrderItemSerializer(many=True, read_only=True)
    supplier_name = serializers.CharField(source='supplier.company_name', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)

    class Meta:
        model = PurchaseOrder
        fields = [
            'id', 'po_number', 'supplier', 'supplier_name',
            'warehouse', 'warehouse_name', 'status',
            'total_amount', 'return_amount', 'amount_paid', 'balance', 'payment_status',
            'expected_date', 'notes', 'vendor_acknowledged_at', 'vendor_note',
            'items', 'created_at',
        ]
        read_only_fields = fields


class POLineSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=15, decimal_places=3)
    unit_cost = serializers.DecimalField(max_digits=15, decimal_places=2)


class PurchaseOrderCreateSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField()
    warehouse_id = serializers.UUIDField()
    expected_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, default='', allow_blank=True)
    items = POLineSerializer(many=True)


class PurchaseOrderUpdateSerializer(serializers.Serializer):
    supplier_id = serializers.UUIDField(required=False)
    warehouse_id = serializers.UUIDField(required=False)
    expected_date = serializers.DateField(required=False, allow_null=True)
    notes = serializers.CharField(required=False, allow_blank=True)
    items = POLineSerializer(many=True, required=False)


class ReceiveLineSerializer(serializers.Serializer):
    item_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=15, decimal_places=3)


class ReceiveGoodsSerializer(serializers.Serializer):
    """Leave `items` empty to receive everything that is pending."""
    items = ReceiveLineSerializer(many=True, required=False)
    notes = serializers.CharField(required=False, default='', allow_blank=True)


class GoodsReceiptItemSerializer(ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)

    class Meta:
        model = GoodsReceiptItem
        fields = ['id', 'po_item', 'product', 'product_name', 'quantity', 'unit_cost']


class GoodsReceiptSerializer(ModelSerializer):
    items = GoodsReceiptItemSerializer(many=True, read_only=True)
    po_number = serializers.CharField(source='purchase_order.po_number', read_only=True)

    class Meta:
        model = GoodsReceipt
        fields = ['id', 'grn_number', 'purchase_order', 'po_number', 'warehouse', 'notes',
                  'received_by', 'items', 'created_at']
