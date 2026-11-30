from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import MoneyTransfer


class MoneyTransferSerializer(ModelSerializer):
    from_account_name = serializers.CharField(source='from_account.name', read_only=True)
    to_account_name = serializers.CharField(source='to_account.name', read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)

    class Meta:
        model = MoneyTransfer
        fields = [
            'id', 'transfer_number', 'date', 'from_account', 'from_account_name', 'to_account', 'to_account_name',
            'amount', 'reference', 'notes', 'created_by', 'created_by_name', 'created_at',
        ]
        read_only_fields = fields


class MoneyTransferCreateSerializer(serializers.Serializer):
    from_account = serializers.UUIDField()
    to_account = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    date = serializers.DateField(required=False)
    reference = serializers.CharField(required=False, default='', allow_blank=True)
    notes = serializers.CharField(required=False, default='', allow_blank=True)
