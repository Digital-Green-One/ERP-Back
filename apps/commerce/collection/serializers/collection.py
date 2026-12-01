from rest_framework import serializers

from apps.finance.payments.models import Payment


class CollectionCreateSerializer(serializers.Serializer):
    customer_id = serializers.UUIDField()
    sales_order_id = serializers.UUIDField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    method = serializers.ChoiceField(choices=Payment.METHOD_CHOICES)
    reference = serializers.CharField(required=False, default='', allow_blank=True)
    notes = serializers.CharField(required=False, default='', allow_blank=True)
