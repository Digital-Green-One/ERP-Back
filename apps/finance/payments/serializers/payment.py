from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Payment


class PaymentCreateSerializer(serializers.Serializer):
    """Input for paying against an order (purchase or sales)."""
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    method = serializers.ChoiceField(choices=Payment.METHOD_CHOICES)
    reference = serializers.CharField(required=False, default='', allow_blank=True)
    notes = serializers.CharField(required=False, default='', allow_blank=True)


class PaymentSerializer(ModelSerializer):
    class Meta:
        model = Payment
        fields = [
            'id', 'payment_number', 'type', 'source', 'amount', 'method',
            'date', 'reference', 'notes', 'purchase_order', 'sales_order', 'created_at',
        ]
