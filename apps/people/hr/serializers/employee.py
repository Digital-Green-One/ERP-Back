from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Employee


class EmployeeSerializer(ModelSerializer):
    full_name = serializers.CharField(read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True, default=None)
    designation_name = serializers.CharField(source='designation.name', read_only=True, default=None)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True, default=None)
    manager_name = serializers.CharField(source='manager.full_name', read_only=True, default=None)
    shift_name = serializers.CharField(source='shift.name', read_only=True, default=None)
    user_email = serializers.CharField(source='user.email', read_only=True, default=None)
    employee_code = serializers.CharField(required=False, allow_blank=True)

    class Meta:
        model = Employee
        fields = [
            'id', 'employee_code', 'user', 'user_email', 'first_name', 'last_name', 'full_name', 'phone', 'email',
            'national_id', 'date_of_birth', 'gender', 'address', 'emergency_contact',
            'department', 'department_name', 'designation', 'designation_name', 'warehouse', 'warehouse_name',
            'manager', 'manager_name', 'shift', 'shift_name',
            'employment_type', 'joining_date', 'status', 'exit_date', 'exit_reason',
            'bank_name', 'bank_account', 'mobile_wallet', 'notes', 'attributes', 'created_at',
        ]
        read_only_fields = ['status', 'exit_date', 'exit_reason']

    def validate_attributes(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError('Custom fields must be an object of name: value pairs.')
        return value

    def validate_user(self, user):
        if user is None:
            return user
        if not user.is_staff_user:   # a staff member of this organization
            raise serializers.ValidationError('Only a staff login of this organization can belong to an employee.')
        taken = Employee.objects.filter(user=user).exclude(pk=getattr(self.instance, 'pk', None)).first()
        if taken:
            raise serializers.ValidationError(f"This login already belongs to {taken.employee_code} - {taken.full_name}.")
        return user

    def validate(self, data):
        manager = data.get('manager')
        if manager is not None and self.instance is not None and manager.pk == self.instance.pk:
            raise serializers.ValidationError({'manager': 'An employee cannot be their own manager.'})
        return data
