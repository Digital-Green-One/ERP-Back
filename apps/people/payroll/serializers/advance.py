from rest_framework import serializers

from apps.finance.payments.models import Payment
from common.serializers import ModelSerializer
from ..models import SalaryAdvance


class SalaryAdvanceSerializer(ModelSerializer):
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    outstanding = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    payment_number = serializers.CharField(source='payment.payment_number', read_only=True, default=None)

    class Meta:
        model = SalaryAdvance
        fields = ['id', 'advance_number', 'employee', 'employee_code', 'employee_name', 'date', 'amount',
                  'monthly_deduction', 'recovered', 'outstanding', 'status', 'reason', 'payment_number', 'created_at']
        read_only_fields = fields


class AdvanceCreateSerializer(serializers.Serializer):
    employee = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    monthly_deduction = serializers.DecimalField(max_digits=12, decimal_places=2)
    method = serializers.ChoiceField(choices=Payment.METHOD_CHOICES, default='cash')
    money_account = serializers.UUIDField(required=False, allow_null=True)
    date = serializers.DateField(required=False)
    reason = serializers.CharField(required=False, default='', allow_blank=True)
