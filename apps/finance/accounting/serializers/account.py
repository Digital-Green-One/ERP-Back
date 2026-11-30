from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Account, AccountMapping


class AccountSerializer(ModelSerializer):
    parent_code = serializers.CharField(source='parent.code', read_only=True, default=None)

    class Meta:
        model = Account
        fields = ['id', 'code', 'name', 'type', 'parent', 'parent_code', 'description', 'is_system', 'is_active']
        read_only_fields = ['is_system']

    def validate(self, data):
        instance = self.instance
        if instance is not None and instance.is_system:
            locked = {k for k in ('code', 'type', 'parent') if k in data and data[k] != getattr(instance, k)}
            if locked:
                raise serializers.ValidationError(
                    f"{instance.code} is used by automatic posting: only its name and description can change.")
        parent = data.get('parent', getattr(instance, 'parent', None))
        account_type = data.get('type', getattr(instance, 'type', None))
        if parent is not None and parent.type != account_type:
            raise serializers.ValidationError({'type': f"Must match its parent ({parent.get_type_display()})."})
        if parent is not None and instance is not None and parent.pk == instance.pk:
            raise serializers.ValidationError({'parent': 'An account cannot be its own parent.'})
        return data


class AccountMappingSerializer(ModelSerializer):
    account_code = serializers.CharField(source='account.code', read_only=True)
    account_name = serializers.CharField(source='account.name', read_only=True)

    class Meta:
        model = AccountMapping
        fields = ['key', 'account', 'account_code', 'account_name']
