from rest_framework import serializers

from apps.core.identity.services import portal_login_active
from common.phone import normalize_phone
from common.sequences import next_number
from common.serializers import ModelSerializer
from ..models import Customer, CustomerLedger


class CustomerSerializer(ModelSerializer):
    customer_code = serializers.CharField(max_length=50, required=False)
    has_login = serializers.SerializerMethodField()
    login_email = serializers.CharField(source='user.email', read_only=True, default=None)
    login_active = serializers.SerializerMethodField()

    class Meta:
        model = Customer
        fields = [
            'id', 'customer_code', 'name', 'phone', 'email', 'address', 'type',
            'credit_limit', 'ledger_balance', 'auto_created', 'is_active', 'has_login', 'login_email', 'login_active',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'ledger_balance', 'auto_created', 'created_at', 'updated_at']

    def validate_phone(self, value):
        normalized = normalize_phone(value)
        if len(normalized) < 6:
            raise serializers.ValidationError('Enter a valid phone number.')
        qs = Customer.objects.filter(phone_normalized=normalized)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        clash = qs.first()
        if clash:
            raise serializers.ValidationError(f"This phone already belongs to {clash.customer_code} - {clash.name}.")
        return value

    def get_has_login(self, obj):
        return obj.user_id is not None

    def validate_customer_code(self, value):
        qs = Customer.objects.filter(customer_code=value)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise serializers.ValidationError('Customer code already exists.')
        return value

    def create(self, validated_data):
        if not validated_data.get('customer_code'):
            validated_data['customer_code'] = next_number('CUS', Customer, 'customer_code')
        return super().create(validated_data)

    def get_login_active(self, obj):
        return portal_login_active(obj)


class CustomerInputSerializer(serializers.Serializer):
    """Customer by phone/email: used if it exists, created automatically if not."""
    phone = serializers.CharField(max_length=20, required=False, default='', allow_blank=True)
    name = serializers.CharField(max_length=200, required=False, default='', allow_blank=True)
    email = serializers.EmailField(required=False, default='', allow_blank=True)
    address = serializers.CharField(required=False, default='', allow_blank=True)
    type = serializers.ChoiceField(choices=Customer.TYPE_CHOICES, default='retail')

    def validate(self, attrs):
        if not attrs['phone'] and not attrs['email']:
            raise serializers.ValidationError('Give the customer phone or email.')
        return attrs


def validate_one_customer(attrs, required=True):
    if attrs.get('customer_id') and attrs.get('customer'):
        raise serializers.ValidationError('Send customer_id or customer, not both.')
    if required and not attrs.get('customer_id') and not attrs.get('customer'):
        raise serializers.ValidationError('Send customer_id, or customer {phone, name}.')
    return attrs


class CustomerLedgerSerializer(ModelSerializer):
    customer_name = serializers.CharField(source='customer.name', read_only=True)
    order_number = serializers.CharField(source='sales_order.order_number', read_only=True, default=None)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)

    class Meta:
        model = CustomerLedger
        fields = [
            'id', 'date', 'customer', 'customer_name', 'entry_type', 'sales_order', 'order_number',
            'payment', 'reference', 'description', 'debit', 'credit', 'balance_after',
            'created_by', 'created_by_name', 'created_at',
        ]
