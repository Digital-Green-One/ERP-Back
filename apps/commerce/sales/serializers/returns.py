from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import SalesReturn, SalesReturnItem


class ReturnLineSerializer(serializers.Serializer):
    item_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=15, decimal_places=3, help_text='In pieces')


class SalesReturnCreateSerializer(serializers.Serializer):
    returned_at = serializers.DateTimeField(help_text='When the goods came back: date AND time (mandatory)')
    return_type = serializers.ChoiceField(choices=SalesReturn.TYPE_CHOICES, default='market_return')
    items = ReturnLineSerializer(many=True, required=False)
    reason = serializers.CharField(required=False, default='', allow_blank=True)
    refund_method = serializers.ChoiceField(choices=SalesReturn.REFUND_CHOICES, default='credit')
    restock = serializers.BooleanField(default=True)


class SalesReturnItemSerializer(ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)

    class Meta:
        model = SalesReturnItem
        fields = ['id', 'order_item', 'product', 'product_name', 'quantity', 'amount', 'cost']


class SalesReturnSerializer(ModelSerializer):
    items = SalesReturnItemSerializer(many=True, read_only=True)
    order_number = serializers.CharField(source='sales_order.order_number', read_only=True)
    customer_name = serializers.CharField(source='sales_order.customer.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)
    return_type_display = serializers.CharField(source='get_return_type_display', read_only=True)

    class Meta:
        model = SalesReturn
        fields = [
            'id', 'return_number', 'returned_at', 'return_type', 'return_type_display', 'sales_order',
            'order_number', 'customer_name', 'warehouse', 'reason', 'refund_method', 'restocked', 'total_amount', 'total_cost',
            'refund_paid', 'items', 'created_by', 'created_by_name', 'created_at',
        ]
