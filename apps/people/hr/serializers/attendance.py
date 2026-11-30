from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Attendance, Employee


class AttendanceSerializer(ModelSerializer):
    employee_code = serializers.CharField(source='employee.employee_code', read_only=True)
    employee_name = serializers.CharField(source='employee.full_name', read_only=True)
    department_name = serializers.CharField(source='employee.department.name', read_only=True, default=None)
    shift_name = serializers.CharField(source='shift.name', read_only=True, default=None)

    class Meta:
        model = Attendance
        fields = ['id', 'employee', 'employee_code', 'employee_name', 'department_name', 'date', 'status',
                  'shift', 'shift_name', 'check_in', 'check_out', 'late_minutes', 'worked_minutes', 'source', 'note']
        read_only_fields = fields


class AttendanceMarkSerializer(serializers.Serializer):
    employee = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.all())
    date = serializers.DateField()
    status = serializers.ChoiceField(choices=Attendance.STATUS_CHOICES)
    check_in = serializers.DateTimeField(required=False, allow_null=True)
    check_out = serializers.DateTimeField(required=False, allow_null=True)
    note = serializers.CharField(required=False, default='', allow_blank=True)


class CheckSerializer(serializers.Serializer):
    employee = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.filter(status='active'))


class DaySerializer(serializers.Serializer):
    date = serializers.DateField()


class MonthSerializer(serializers.Serializer):
    month = serializers.RegexField(r'^\d{4}-\d{2}$', required=False)
    department = serializers.UUIDField(required=False)
    warehouse = serializers.UUIDField(required=False)
