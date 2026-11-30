from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import ProductionRun, ProductionScan
from .base import validate_overrides


class ProductionRunSerializer(ModelSerializer):
    machine_code = serializers.CharField(source='machine.code', read_only=True)
    operator_name = serializers.CharField(source='operator.full_name', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)
    batch_number = serializers.CharField(source='batch.batch_number', read_only=True)
    cost_per_unit = serializers.DecimalField(source='batch.cost_per_unit', max_digits=15, decimal_places=4, read_only=True)
    total_quantity = serializers.DecimalField(max_digits=15, decimal_places=3, read_only=True)

    class Meta:
        model = ProductionRun
        fields = [
            'id', 'run_number', 'machine', 'machine_code', 'operator', 'operator_name',
            'bom', 'product', 'product_name', 'warehouse', 'batch', 'batch_number', 'status',
            'target_quantity', 'scanned_quantity', 'manual_quantity', 'total_quantity',
            'counted_quantity', 'cost_per_unit', 'started_at', 'ended_at', 'last_scan_at', 'notes',
        ]
        read_only_fields = fields


class StartRunSerializer(serializers.Serializer):
    machine_id = serializers.UUIDField()
    bom_id = serializers.UUIDField(required=False, allow_null=True)
    warehouse_id = serializers.UUIDField(required=False, allow_null=True)
    operator_id = serializers.UUIDField(required=False, allow_null=True, help_text='Defaults to you')
    source_name = serializers.CharField(required=False, default='', allow_blank=True)
    cost_overrides = serializers.DictField(required=False, default=dict, validators=[validate_overrides])
    target_quantity = serializers.DecimalField(max_digits=15, decimal_places=3, required=False, default=0)
    notes = serializers.CharField(required=False, default='', allow_blank=True)


class ScanSerializer(serializers.Serializer):
    """Send either run_id or machine_code (a device using X-Machine-Key only needs `code`)."""
    code = serializers.CharField(required=False, default='', allow_blank=True)
    serial = serializers.CharField(required=False, allow_null=True, allow_blank=True)
    run_id = serializers.UUIDField(required=False, allow_null=True)
    machine_code = serializers.CharField(required=False, allow_blank=True)


class ManualEntrySerializer(serializers.Serializer):
    quantity = serializers.DecimalField(max_digits=15, decimal_places=3)
    reason = serializers.CharField()


class CloseRunSerializer(serializers.Serializer):
    counted_quantity = serializers.DecimalField(max_digits=15, decimal_places=3, required=False, allow_null=True)
    notes = serializers.CharField(required=False, default='', allow_blank=True)


class ProductionScanSerializer(ModelSerializer):
    machine_code = serializers.CharField(source='machine.code', read_only=True)
    operator_name = serializers.CharField(source='operator.full_name', read_only=True, default=None)

    class Meta:
        model = ProductionScan
        fields = ['id', 'run', 'machine', 'machine_code', 'operator', 'operator_name', 'source',
                  'code', 'serial', 'quantity', 'unit_cost', 'approved_by', 'reason', 'created_at']
