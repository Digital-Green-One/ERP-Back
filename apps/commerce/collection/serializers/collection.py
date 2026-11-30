from rest_framework import serializers
from common.serializers import ModelSerializer
from ..models import DailyCollection


class DailyCollectionSerializer(ModelSerializer):
    customer_name = serializers.CharField(
        source='customer.name', read_only=True
    )
    collector_name = serializers.CharField(
        source='collector.full_name', read_only=True
    )
    order_number = serializers.CharField(
        source='sales_order.order_number', read_only=True, default=''
    )

    class Meta:
        model = DailyCollection
        fields = [
            'id', 'collection_number', 'date',
            'customer', 'customer_name',
            'sales_order', 'order_number',
            'amount', 'method', 'reference', 'notes', 'source', 'allocations',
            'collector', 'collector_name', 'created_at',
        ]
        read_only_fields = fields


class CollectionCreateSerializer(serializers.Serializer):
    customer_id = serializers.UUIDField()
    sales_order_id = serializers.UUIDField(required=False, allow_null=True)
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    method = serializers.ChoiceField(choices=DailyCollection.METHOD_CHOICES)
    reference = serializers.CharField(required=False, default='', allow_blank=True)
    notes = serializers.CharField(required=False, default='', allow_blank=True)
    source = serializers.ChoiceField(choices=DailyCollection.SOURCE_CHOICES, default='field')
