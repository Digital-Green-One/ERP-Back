from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import ProductionBatch


class ProductionBatchSerializer(ModelSerializer):
    finished_product_name = serializers.CharField(source='finished_product.name', read_only=True)
    bom_description = serializers.CharField(source='bom.description', read_only=True)
    machine_code = serializers.CharField(source='machine.code', read_only=True, default=None)
    operator_name = serializers.CharField(source='operator.full_name', read_only=True, default=None)
    supplier_name = serializers.CharField(source='supplier.company_name', read_only=True, default=None)

    class Meta:
        model = ProductionBatch
        fields = [
            'id', 'batch_number', 'bom', 'bom_description',
            'finished_product', 'finished_product_name',
            'warehouse', 'production_date', 'quantity_produced',
            'source_name', 'supplier', 'supplier_name', 'machine', 'machine_code',
            'operator', 'operator_name', 'entry_mode', 'cost_overrides', 'is_flagged',
            'material_consumed_cost', 'raw_material_cost', 'coating_cost', 'labor_cost',
            'electricity_cost', 'packaging_cost', 'machine_cost', 'overhead_cost',
            'total_cost', 'cost_per_unit', 'notes', 'created_at',
        ]
        read_only_fields = fields
