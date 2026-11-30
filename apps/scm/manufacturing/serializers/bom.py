from decimal import Decimal

from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import BillOfMaterials, BOMItem, ProductionCostComponent
from .base import validate_overrides


class BOMItemSerializer(ModelSerializer):
    raw_material_name = serializers.CharField(source='raw_material.name', read_only=True)
    raw_material_sku = serializers.CharField(source='raw_material.sku', read_only=True)

    class Meta:
        model = BOMItem
        fields = ['id', 'raw_material', 'raw_material_sku', 'raw_material_name', 'quantity_needed']


class CostComponentSerializer(ModelSerializer):
    basis = serializers.ChoiceField(choices=ProductionCostComponent.BASIS_CHOICES, required=False,
                                    help_text='Default: per_batch for machine/overhead, per_unit otherwise')

    class Meta:
        model = ProductionCostComponent
        fields = ['id', 'type', 'basis', 'description', 'amount']

    def validate_amount(self, value):
        if value < 0:
            raise serializers.ValidationError('Amount cannot be negative.')
        return value


class BOMSerializer(ModelSerializer):
    items = BOMItemSerializer(many=True, read_only=True)
    cost_components = CostComponentSerializer(many=True, read_only=True)
    finished_product_name = serializers.CharField(source='finished_product.name', read_only=True)
    estimated_unit_cost = serializers.SerializerMethodField()

    class Meta:
        model = BillOfMaterials
        fields = [
            'id', 'finished_product', 'finished_product_name',
            'description', 'items', 'cost_components', 'estimated_unit_cost',
        ]

    def get_estimated_unit_cost(self, obj):
        """Materials at today's average cost + per-unit cost lines (per-batch lines excluded)."""
        materials = sum(i.quantity_needed * i.raw_material.cost_price for i in obj.items.all())
        per_unit = sum(c.amount for c in obj.cost_components.all() if c.basis == 'per_unit')
        return str(round(materials + per_unit, 4))


class BOMLineSerializer(serializers.Serializer):
    raw_material_id = serializers.UUIDField()
    quantity_needed = serializers.DecimalField(max_digits=15, decimal_places=3, min_value=Decimal('0.001'))


class BOMCreateSerializer(serializers.Serializer):
    finished_product = serializers.UUIDField()
    description = serializers.CharField(required=False, default='', allow_blank=True)
    items = BOMLineSerializer(many=True)
    cost_components = CostComponentSerializer(many=True, required=False, default=list)


class BOMUpdateSerializer(serializers.Serializer):
    description = serializers.CharField(required=False, allow_blank=True)
    items = BOMLineSerializer(many=True, required=False)
    cost_components = CostComponentSerializer(many=True, required=False)


class ProduceSerializer(serializers.Serializer):
    bom_id = serializers.UUIDField()
    quantity = serializers.DecimalField(max_digits=15, decimal_places=3)
    warehouse_id = serializers.UUIDField()
    source_name = serializers.CharField(required=False, default='', allow_blank=True)
    machine_id = serializers.UUIDField(required=False, allow_null=True)
    operator_id = serializers.UUIDField(required=False, allow_null=True)
    supplier_id = serializers.UUIDField(required=False, allow_null=True)
    cost_overrides = serializers.DictField(required=False, default=dict, validators=[validate_overrides],
                                           help_text='Per-unit cost by type for this source')
    notes = serializers.CharField(required=False, default='', allow_blank=True)
