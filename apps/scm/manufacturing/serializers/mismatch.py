from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import ProductionMismatch


class ProductionMismatchSerializer(ModelSerializer):
    machine_code = serializers.CharField(source='machine.code', read_only=True, default=None)
    operator_name = serializers.CharField(source='operator.full_name', read_only=True, default=None)
    product_name = serializers.CharField(source='product.name', read_only=True, default=None)
    run_number = serializers.CharField(source='run.run_number', read_only=True, default=None)
    batch_number = serializers.CharField(source='batch.batch_number', read_only=True, default=None)

    class Meta:
        model = ProductionMismatch
        fields = [
            'id', 'type', 'run', 'run_number', 'batch', 'batch_number', 'machine', 'machine_code',
            'operator', 'operator_name', 'product', 'product_name', 'expected_quantity',
            'actual_quantity', 'difference', 'details', 'reported_by', 'is_resolved',
            'resolved_by', 'resolved_at', 'resolution_note', 'created_at',
        ]
        read_only_fields = fields


class ResolveMismatchSerializer(serializers.Serializer):
    resolution_note = serializers.CharField()
