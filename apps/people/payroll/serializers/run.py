from rest_framework import serializers

from apps.finance.payments.models import Payment
from common.serializers import ModelSerializer
from ..models import PayrollRun, Payslip, PayslipLine


class PayslipLineSerializer(ModelSerializer):
    class Meta:
        model = PayslipLine
        fields = ['id', 'kind', 'code', 'name', 'amount', 'is_manual']


class PayslipSerializer(ModelSerializer):
    lines = PayslipLineSerializer(many=True, read_only=True)
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    department_name = serializers.CharField(source='employee.department.name', read_only=True, default=None)
    designation_name = serializers.CharField(source='employee.designation.name', read_only=True, default=None)
    month = serializers.DateField(source='run.month', read_only=True)
    run_number = serializers.CharField(source='run.run_number', read_only=True)
    payment_number = serializers.CharField(source='payment.payment_number', read_only=True, default=None)

    class Meta:
        model = Payslip
        fields = ['id', 'run', 'run_number', 'month', 'employee', 'employee_code', 'employee_name',
                  'department_name', 'designation_name', 'pay_type', 'payment_method', 'days_in_month',
                  'days_worked', 'paid_leave_days', 'unpaid_days', 'late_days', 'pieces', 'gross', 'deductions',
                  'advance_recovery', 'net', 'status', 'payment_number', 'paid_at', 'lines']
        read_only_fields = fields


class PayrollRunSerializer(ModelSerializer):
    payslip_count = serializers.IntegerField(source='payslips.count', read_only=True)
    approved_by_name = serializers.CharField(source='approved_by.full_name', read_only=True, default=None)

    class Meta:
        model = PayrollRun
        fields = ['id', 'run_number', 'month', 'status', 'total_gross', 'total_deductions', 'total_advance_recovery',
                  'total_net', 'payslip_count', 'computed_at', 'approved_by_name', 'approved_at', 'notes', 'created_at']
        read_only_fields = fields


class RunCreateSerializer(serializers.Serializer):
    month = serializers.RegexField(r'^\d{4}-\d{2}$', help_text='YYYY-MM')


class PaySerializer(serializers.Serializer):
    payslips = serializers.ListField(child=serializers.UUIDField(), required=False,
                                     help_text='Empty = every approved payslip')
    method = serializers.ChoiceField(choices=Payment.METHOD_CHOICES, required=False,
                                     help_text="Empty = each employee's own payment method")
    money_account = serializers.UUIDField(required=False, allow_null=True)


class LineCreateSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=PayslipLine.KINDS)
    name = serializers.CharField(max_length=200)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    code = serializers.CharField(max_length=30, required=False, default='ADJUST')
