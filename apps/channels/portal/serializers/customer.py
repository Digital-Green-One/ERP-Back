from rest_framework import serializers

from apps.scm.products.models import Product
from apps.scm.products.services import PricingService
from apps.commerce.sales.models import Customer
from apps.commerce.sales.serializers import OrderLineSerializer
from common.phone import normalize_phone
from common.serializers import ModelSerializer


class CustomerPortalProfileSerializer(ModelSerializer):
    class Meta:
        model = Customer
        fields = ['id', 'customer_code', 'name', 'phone', 'email', 'address', 'type',
                  'credit_limit', 'ledger_balance']
        read_only_fields = ['id', 'customer_code', 'name', 'email', 'type', 'credit_limit', 'ledger_balance']

    def validate_phone(self, value):
        normalized = normalize_phone(value)
        if len(normalized) < 6:
            raise serializers.ValidationError('Enter a valid phone number.')
        if Customer.objects.filter(phone_normalized=normalized).exclude(pk=self.instance.pk).exists():
            # unlike the staff screen, never say whose number it is
            raise serializers.ValidationError('This phone number is already used by another account.')
        return value


class CatalogProductSerializer(ModelSerializer):
    """Product as a customer sees it: their price, no cost or margin."""
    your_price = serializers.SerializerMethodField()
    pack_price_for_you = serializers.SerializerMethodField()
    carton_price_for_you = serializers.SerializerMethodField()
    in_stock = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = ['id', 'sku', 'name', 'unit', 'category', 'pack_size', 'carton_size', 'wholesale_min_qty',
                  'tax_rate', 'your_price', 'pack_price_for_you', 'carton_price_for_you', 'in_stock']

    def _customer_type(self):
        return self.context['customer'].type

    def get_your_price(self, obj):
        return str(PricingService.unit_price(obj, 'piece', 1, self._customer_type()))

    def get_pack_price_for_you(self, obj):
        if obj.pack_size <= 1:
            return None
        return str(PricingService.unit_price(obj, 'pack', 1, self._customer_type()))

    def get_carton_price_for_you(self, obj):
        if obj.carton_size <= 1:
            return None
        return str(PricingService.unit_price(obj, 'carton', 1, self._customer_type()))

    def get_in_stock(self, obj):
        warehouse_id = self.context.get('warehouse_id')
        records = obj.inventory_records.all()
        if warehouse_id:
            records = [r for r in records if str(r.warehouse_id) == str(warehouse_id)]
        return any(r.quantity > 0 for r in records)


class PortalOrderCreateSerializer(serializers.Serializer):
    warehouse_id = serializers.UUIDField()
    notes = serializers.CharField(required=False, default='', allow_blank=True)
    shipping_address = serializers.CharField(required=False, default='', allow_blank=True)
    items = OrderLineSerializer(many=True)
