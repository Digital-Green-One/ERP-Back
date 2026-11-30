from rest_framework import serializers
from common.serializers import ModelSerializer
from ..models import DailyClosing


class DailyClosingSerializer(ModelSerializer):
    warehouse_name = serializers.CharField(
        source='warehouse.name', read_only=True
    )
    closed_by_name = serializers.CharField(
        source='closed_by.full_name', read_only=True
    )

    class Meta:
        model = DailyClosing
        fields = [
            'id', 'date', 'warehouse', 'warehouse_name',
            'total_sales', 'total_cash_sales', 'total_card_sales', 'total_due_sales',
            'total_collections', 'total_refunds', 'total_expenses',
            'cash_in_drawer', 'bank_deposits', 'expected_cash', 'cash_difference',
            'net_cash_position', 'total_orders',
            'total_outstanding', 'notes',
            'closed_by', 'closed_by_name', 'created_at',
        ]
        read_only_fields = fields


class CloseDaySerializer(serializers.Serializer):
    date = serializers.DateField()
    warehouse_id = serializers.UUIDField()
    bank_deposits = serializers.DecimalField(
        max_digits=15, decimal_places=2, default=0
    )
    cash_in_drawer = serializers.DecimalField(
        max_digits=15, decimal_places=2
    )
    # empty = the shop's cash expenses recorded for the day (Expenses module), or 0
    total_expenses = serializers.DecimalField(
        max_digits=15, decimal_places=2, required=False, allow_null=True, default=None
    )
    notes = serializers.CharField(required=False, default='', allow_blank=True)
