from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import PurchaseReturn, PurchaseReturnItem
from .order import ReceiveLineSerializer


class PurchaseReturnCreateSerializer(serializers.Serializer):
    items = ReceiveLineSerializer(many=True)
    reason = serializers.CharField(required=False, default='', allow_blank=True)


class PurchaseReturnItemSerializer(ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)

    class Meta:
        model = PurchaseReturnItem
        fields = ['id', 'po_item', 'product', 'product_name', 'quantity', 'unit_cost', 'total']


class PurchaseReturnSerializer(ModelSerializer):
    items = PurchaseReturnItemSerializer(many=True, read_only=True)
    po_number = serializers.CharField(source='purchase_order.po_number', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)

    class Meta:
        model = PurchaseReturn
        fields = ['id', 'return_number', 'purchase_order', 'po_number', 'warehouse', 'reason',
                  'total_amount', 'items', 'created_by', 'created_by_name', 'created_at']
