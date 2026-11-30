from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Employee, LeaveRequest


class EmployeeLeaveSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=['resigned', 'terminated'])
    exit_date = serializers.DateField()
    reason = serializers.CharField(required=False, default='', allow_blank=True)


class LeaveRequestSerializer(ModelSerializer):
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    leave_type_name = serializers.CharField(source='leave_type.name', read_only=True)
    decided_by_name = serializers.CharField(source='decided_by.full_name', read_only=True, default=None)

    class Meta:
        model = LeaveRequest
        fields = ['id', 'employee', 'employee_code', 'employee_name', 'leave_type', 'leave_type_name',
                  'start_date', 'end_date', 'days', 'reason', 'status', 'decided_by', 'decided_by_name',
                  'decided_at', 'decision_note', 'created_at']
        read_only_fields = fields


class LeaveRequestCreateSerializer(serializers.Serializer):
    employee = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.all(), required=False)
    leave_type = serializers.UUIDField()
    start_date = serializers.DateField()
    end_date = serializers.DateField()
    reason = serializers.CharField(required=False, default='', allow_blank=True)


class DecisionSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, default='', allow_blank=True)
