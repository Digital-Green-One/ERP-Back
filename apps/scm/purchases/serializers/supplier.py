from django.db.models import Count, Q, Sum
from rest_framework import serializers

from apps.core.identity.services import portal_login_active
from common.phone import normalize_phone
from common.sequences import next_number
from common.serializers import ModelSerializer
from ..models import Supplier


# Orders that count towards what we bought / owe (drafts and cancelled orders don't).
COUNTED_PO = ~Q(purchase_orders__status__in=['draft', 'cancelled'])


def with_supplier_totals(queryset):
    """Annotate suppliers with purchase totals so the list shows what we owe each one."""
    return queryset.annotate(
        total_purchased=Sum('purchase_orders__total_amount', filter=COUNTED_PO),
        balance_payable=Sum('purchase_orders__balance', filter=COUNTED_PO),
        open_orders=Count('purchase_orders', filter=COUNTED_PO & ~Q(purchase_orders__status='received')),
    )


class SupplierSerializer(ModelSerializer):
    # Leave empty to get the next SUP-#### number
    supplier_code = serializers.CharField(max_length=50, required=False, allow_blank=True)
    has_login = serializers.SerializerMethodField()
    login_email = serializers.CharField(source='user.email', read_only=True, default=None)
    login_active = serializers.SerializerMethodField()
    total_purchased = serializers.SerializerMethodField()
    balance_payable = serializers.SerializerMethodField()
    open_orders = serializers.SerializerMethodField()

    class Meta:
        model = Supplier
        fields = [
            'id', 'supplier_code', 'company_name', 'contact_person', 'phone', 'email',
            'address', 'is_active', 'has_login', 'login_email', 'login_active',
            'total_purchased', 'balance_payable', 'open_orders', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

    def get_has_login(self, obj):
        return obj.user_id is not None

    def _totals(self, obj):
        # list/detail come annotated (with_supplier_totals); create/update responses compute them once
        if not hasattr(obj, 'total_purchased'):
            totals = with_supplier_totals(Supplier.objects.filter(pk=obj.pk)).values(
                'total_purchased', 'balance_payable', 'open_orders').first() or {}
            for key, value in totals.items():
                setattr(obj, key, value)
        return obj

    def get_total_purchased(self, obj):
        return str(self._totals(obj).total_purchased or 0)

    def get_balance_payable(self, obj):
        return str(self._totals(obj).balance_payable or 0)

    def get_open_orders(self, obj):
        return self._totals(obj).open_orders or 0

    def validate_supplier_code(self, value):
        value = (value or '').strip()
        if value:
            clash = Supplier.objects.filter(supplier_code__iexact=value)
            if self.instance:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError(f"Supplier code '{value}' is already used.")
        return value

    def validate_phone(self, value):
        normalized = normalize_phone(value)
        if not normalized or len(normalized) < 6:
            raise serializers.ValidationError('Enter a valid phone number.')
        others = Supplier.objects.exclude(pk=self.instance.pk) if self.instance else Supplier.objects.all()
        for other in others.only('phone', 'company_name'):
            if normalize_phone(other.phone) == normalized:
                raise serializers.ValidationError(f"This phone already belongs to {other.company_name}.")
        return value.strip()

    def create(self, validated_data):
        if not validated_data.get('supplier_code'):
            validated_data['supplier_code'] = next_number('SUP', Supplier, 'supplier_code')
        return super().create(validated_data)

    def update(self, instance, validated_data):
        if 'supplier_code' in validated_data and not validated_data['supplier_code']:
            validated_data.pop('supplier_code')   # keep the existing code instead of blanking it
        return super().update(instance, validated_data)

    def get_login_active(self, obj):
        return portal_login_active(obj)
