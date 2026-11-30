from rest_framework import serializers
from django.db.models import Q
from common.serializers import ModelSerializer

from ..models import Product, ProductPrice


class ProductSerializer(ModelSerializer):
    category_name = serializers.CharField(
        source='category.name', read_only=True
    )
    total_stock = serializers.SerializerMethodField()
    # Optional label for the price history when the selling prices change, e.g. "Supplier increase"
    price_change_note = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=300)

    class Meta:
        model = Product
        fields = [
            'price_change_note',
            'id', 'sku', 'name', 'type', 'category', 'category_name',
            'unit', 'barcode', 'pack_barcode', 'carton_barcode',
            'cost_price', 'last_cost', 'wholesale_price', 'retail_price', 'wholesale_min_qty', 'wholesale_moq',
            'pack_size', 'pack_price', 'carton_size', 'carton_price',
            'tax_rate', 'min_stock_level',
            'is_active', 'total_stock', 'created_at',
        ]
        read_only_fields = ['id', 'last_cost', 'created_at']

    def _label_price_change(self, product, note):
        request = self.context.get('request')
        product._price_note = note
        product._price_changed_by = getattr(request, 'user', None)

    def create(self, validated_data):
        note = validated_data.pop('price_change_note', '')
        product = Product(**validated_data)
        self._label_price_change(product, note)
        product.save()
        return product

    def update(self, instance, validated_data):
        self._label_price_change(instance, validated_data.pop('price_change_note', ''))
        return super().update(instance, validated_data)

    def validate(self, attrs):
        self._validate_prices(attrs)
        # A scanned code must point to exactly one product/unit
        codes = {}
        for field in ('barcode', 'pack_barcode', 'carton_barcode'):
            code = attrs.get(field, getattr(self.instance, field, '') if self.instance else '')
            if code:
                if code in codes.values():
                    raise serializers.ValidationError({field: 'Barcodes of one product must be different.'})
                codes[field] = code
        for field, code in codes.items():
            clash = Product.objects.filter(
                Q(barcode=code) | Q(pack_barcode=code) | Q(carton_barcode=code)
            )
            if self.instance:
                clash = clash.exclude(pk=self.instance.pk)
            if clash.exists():
                raise serializers.ValidationError({field: f"Barcode '{code}' is already used by another product."})
        return attrs

    def _validate_prices(self, attrs):
        """Prices must make sense together (works for partial updates too)."""
        def value(field):
            if field in attrs:
                return attrs[field]
            return getattr(self.instance, field, None) if self.instance else None

        errors = {}
        for field in ('cost_price', 'retail_price', 'wholesale_price', 'pack_price', 'carton_price',
                      'wholesale_min_qty', 'wholesale_moq', 'tax_rate'):
            v = value(field)
            if v is not None and v < 0:
                errors[field] = 'Cannot be negative.'
        for field in ('pack_size', 'carton_size'):
            v = value(field)
            if v is not None and v < 1:
                errors[field] = 'Must be at least 1.'

        retail, wholesale, min_qty = value('retail_price'), value('wholesale_price'), value('wholesale_min_qty')
        if retail and wholesale and wholesale > retail:
            errors['wholesale_price'] = 'Wholesale price cannot be higher than the retail price.'
        if min_qty and min_qty > 0 and not wholesale:
            errors['wholesale_min_qty'] = 'Set a wholesale price to use a wholesale minimum quantity.'
        if errors:
            raise serializers.ValidationError(errors)

    def get_total_stock(self, obj):
        total = sum(
            inv.quantity for inv in obj.inventory_records.all()
        )
        return str(total)


class ProductPriceSerializer(ModelSerializer):
    changed_by_name = serializers.CharField(source='changed_by.full_name', read_only=True, default=None)

    class Meta:
        model = ProductPrice
        fields = [
            'id', 'retail_price', 'wholesale_price', 'pack_price', 'carton_price',
            'is_active', 'effective_from', 'effective_to', 'note', 'changed_by_name',
        ]
        read_only_fields = fields


# ── lightweight serializer for barcode lookups ──
class ProductScanSerializer(ModelSerializer):
    """Compact serializer for a barcode scan response."""
    total_stock = serializers.SerializerMethodField()

    class Meta:
        model = Product
        fields = [
            'id', 'sku', 'name', 'barcode', 'pack_barcode', 'carton_barcode', 'unit',
            'cost_price', 'retail_price', 'wholesale_price', 'wholesale_min_qty', 'wholesale_moq',
            'pack_size', 'pack_price',
            'carton_size', 'carton_price', 'tax_rate',
            'total_stock',
        ]

    def get_total_stock(self, obj):
        total = sum(
            inv.quantity for inv in obj.inventory_records.all()
        )
        return str(total)
