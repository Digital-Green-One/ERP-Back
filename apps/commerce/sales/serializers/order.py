from decimal import Decimal

from rest_framework import serializers

from apps.finance.payments.models import Payment
from common.serializers import ModelSerializer
from ..models import SalesOrder, SalesOrderItem
from .customer import CustomerInputSerializer, validate_one_customer


class SalesOrderItemSerializer(ModelSerializer):
    product_name = serializers.CharField(source='product.name', read_only=True)
    product_sku = serializers.CharField(source='product.sku', read_only=True)

    class Meta:
        model = SalesOrderItem
        fields = [
            'id', 'product', 'product_sku', 'product_name',
            'sale_unit', 'sale_quantity', 'sale_unit_price',
            'quantity', 'unit_price', 'cost_price',
            'discount_amount', 'tax_rate', 'tax_amount', 'total',
            'line_cost', 'line_profit', 'returned_quantity',
        ]


class SalesOrderSerializer(ModelSerializer):
    items = SalesOrderItemSerializer(many=True, read_only=True)
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)
    margin_pct = serializers.SerializerMethodField()

    class Meta:
        model = SalesOrder
        fields = [
            'id', 'order_number', 'customer', 'customer_name',
            'warehouse', 'warehouse_name', 'order_type', 'channel', 'status',
            'subtotal', 'discount_amount', 'tax_amount', 'total_amount',
            'total_cost', 'profit', 'margin_pct', 'returned_amount',
            'amount_paid', 'balance', 'payment_status',
            'notes', 'shipping_address', 'carrier', 'tracking_number',
            'confirmed_at', 'shipped_at', 'delivered_at', 'cancelled_at', 'cancel_reason',
            'items', 'created_at', 'created_by', 'created_by_name',
        ]
        read_only_fields = fields

    def get_margin_pct(self, obj):
        revenue = obj.subtotal - obj.discount_amount
        if revenue <= 0:
            return '0'
        return str(round(obj.profit / revenue * 100, 2))


class OrderLineSerializer(serializers.Serializer):
    product_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=15, decimal_places=3, min_value=Decimal('0.001'))
    unit_type = serializers.ChoiceField(choices=['piece', 'pack', 'carton'], default='piece')
    unit_price = serializers.DecimalField(max_digits=15, decimal_places=2, required=False, allow_null=True,
                                          help_text='Override price per sale unit')
    discount = serializers.DecimalField(max_digits=15, decimal_places=2, required=False, default=0)


class InitialPaymentSerializer(serializers.Serializer):
    """Money the customer pays while the order is being created (advance / full payment)."""
    amount = serializers.DecimalField(max_digits=15, decimal_places=2, min_value=Decimal('0.01'))
    method = serializers.ChoiceField(choices=Payment.METHOD_CHOICES)
    reference = serializers.CharField(required=False, default='', allow_blank=True)


class SalesOrderCreateSerializer(serializers.Serializer):
    customer_id = serializers.UUIDField(required=False, allow_null=True)
    customer = CustomerInputSerializer(required=False)
    warehouse_id = serializers.UUIDField()
    discount = serializers.DecimalField(max_digits=15, decimal_places=2, default=0)
    notes = serializers.CharField(required=False, default='', allow_blank=True)
    shipping_address = serializers.CharField(required=False, default='', allow_blank=True)
    items = OrderLineSerializer(many=True)
    # items = [{"product_id": "uuid", "quantity": 10, "unit_type": "piece"}, ...]
    payment = InitialPaymentSerializer(required=False, allow_null=True)

    def validate(self, attrs):
        if not attrs.get('items'):
            raise serializers.ValidationError({'items': 'Add at least one product.'})
        return validate_one_customer(attrs)


class SalesOrderUpdateSerializer(serializers.Serializer):
    warehouse_id = serializers.UUIDField(required=False)
    discount = serializers.DecimalField(max_digits=15, decimal_places=2, required=False)
    notes = serializers.CharField(required=False, allow_blank=True)
    shipping_address = serializers.CharField(required=False, allow_blank=True)
    items = OrderLineSerializer(many=True, required=False)


class ShipSerializer(serializers.Serializer):
    carrier = serializers.CharField(required=False, default='', allow_blank=True)
    tracking_number = serializers.CharField(required=False, default='', allow_blank=True)
    shipping_address = serializers.CharField(required=False, default='', allow_blank=True)


class CancelSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, default='', allow_blank=True)
