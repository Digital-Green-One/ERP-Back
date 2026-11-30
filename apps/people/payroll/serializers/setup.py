from decimal import Decimal

from django.db import transaction
from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import PieceRate, SalaryComponent, SalaryStructure, SalaryStructureLine


class SalaryComponentSerializer(ModelSerializer):
    class Meta:
        model = SalaryComponent
        fields = ['id', 'code', 'name', 'percent_of_basic', 'is_active']


class StructureLineSerializer(ModelSerializer):
    component_code = serializers.CharField(source='component.code', read_only=True)
    component_name = serializers.CharField(source='component.name', read_only=True)

    class Meta:
        model = SalaryStructureLine
        fields = ['component', 'component_code', 'component_name', 'amount']


class SalaryStructureSerializer(ModelSerializer):
    """A salary with its allowance lines. Lines left out on create get each active component's % of basic."""
    lines = StructureLineSerializer(many=True, required=False)
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    gross = serializers.SerializerMethodField()

    class Meta:
        model = SalaryStructure
        fields = ['id', 'employee', 'employee_code', 'employee_name', 'effective_from', 'pay_type', 'basic',
                  'daily_rate', 'payment_method', 'notes', 'lines', 'gross', 'created_at']

    def get_gross(self, structure):
        return structure.basic + sum((l.amount for l in structure.lines.all()), 0)

    def validate(self, data):
        pay_type = data.get('pay_type', getattr(self.instance, 'pay_type', 'monthly'))
        if pay_type == 'monthly' and not data.get('basic', getattr(self.instance, 'basic', 0)):
            raise serializers.ValidationError({'basic': 'A monthly salary needs a basic amount.'})
        if pay_type == 'daily' and not data.get('daily_rate', getattr(self.instance, 'daily_rate', 0)):
            raise serializers.ValidationError({'daily_rate': 'A daily wage needs a daily rate.'})
        return data

    @transaction.atomic
    def create(self, validated):
        lines = validated.pop('lines', None)
        structure = SalaryStructure.objects.create(**validated)
        if lines is None:   # default allowances from the components' % of basic
            lines = [{'component': c, 'amount': (structure.basic * c.percent_of_basic / 100).quantize(Decimal('0.01'))}
                     for c in SalaryComponent.objects.filter(is_active=True, percent_of_basic__gt=0)]
        self._write_lines(structure, lines)
        return structure

    @transaction.atomic
    def update(self, structure, validated):
        lines = validated.pop('lines', None)
        structure = super().update(structure, validated)
        if lines is not None:
            structure.lines.all().delete()
            self._write_lines(structure, lines)
        return structure

    @staticmethod
    def _write_lines(structure, lines):
        SalaryStructureLine.objects.bulk_create([
            SalaryStructureLine(structure=structure, component=l['component'], amount=l['amount'])
            for l in lines if l['amount']
        ])


class PieceRateSerializer(ModelSerializer):
    product_sku = serializers.CharField(source='product.sku', read_only=True)
    product_name = serializers.CharField(source='product.name', read_only=True)

    class Meta:
        model = PieceRate
        fields = ['id', 'product', 'product_sku', 'product_name', 'rate', 'is_active']
