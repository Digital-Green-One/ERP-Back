from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import MoneyAccount


class MoneyAccountSerializer(ModelSerializer):
    type_display = serializers.CharField(source='get_type_display', read_only=True)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True, default=None)

    class Meta:
        model = MoneyAccount
        fields = [
            'id', 'code', 'name', 'type', 'type_display', 'warehouse', 'warehouse_name',
            'bank_name', 'account_number', 'opening_balance', 'is_default', 'is_active',
            'created_at', 'updated_at',
        ]

    def validate(self, data):
        account_type = data.get('type', getattr(self.instance, 'type', None))
        if account_type != 'cash' and data.get('warehouse'):
            raise serializers.ValidationError({'warehouse': 'Only a cash account belongs to a shop / factory.'})
        return data
