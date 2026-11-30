from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Department, Designation, Holiday, LeaveType, Shift


class DepartmentSerializer(ModelSerializer):
    head_name = serializers.CharField(source='head.full_name', read_only=True, default=None)

    class Meta:
        model = Department
        fields = ['id', 'code', 'name', 'parent', 'head', 'head_name', 'is_active']


class DesignationSerializer(ModelSerializer):
    class Meta:
        model = Designation
        fields = ['id', 'name', 'description', 'is_active']


class ShiftSerializer(ModelSerializer):
    class Meta:
        model = Shift
        fields = ['id', 'name', 'start_time', 'end_time', 'grace_minutes', 'is_default', 'is_active']


class HolidaySerializer(ModelSerializer):
    class Meta:
        model = Holiday
        fields = ['id', 'date', 'name']


class LeaveTypeSerializer(ModelSerializer):
    class Meta:
        model = LeaveType
        fields = ['id', 'name', 'code', 'days_per_year', 'is_paid', 'is_active']
