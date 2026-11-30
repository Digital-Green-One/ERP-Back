from django.db import transaction
from rest_framework import viewsets

from common.permissions import ANY_EMPLOYEE
from ..models import Department, Designation, Holiday, LeaveType, Shift
from ..serializers import (
    DepartmentSerializer, DesignationSerializer, HolidaySerializer, LeaveTypeSerializer, ShiftSerializer,
)


SETUP_ACCESS = {'read': [ANY_EMPLOYEE], 'write': ['hr']}           # lists everyone may pick from


class RetireMixin:
    """Delete = retire (is_active false): records used elsewhere stay for the history."""

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])


class DepartmentViewSet(RetireMixin, viewsets.ModelViewSet):
    queryset = Department.objects.select_related('head')
    serializer_class = DepartmentSerializer
    filterset_fields = ['is_active', 'parent']
    search_fields = ['code', 'name']
    permission_entity = 'hr.departments'
    role_access = SETUP_ACCESS


class DesignationViewSet(RetireMixin, viewsets.ModelViewSet):
    queryset = Designation.objects.all()
    serializer_class = DesignationSerializer
    filterset_fields = ['is_active']
    search_fields = ['name']
    permission_entity = 'hr.designations'
    role_access = SETUP_ACCESS


class ShiftViewSet(RetireMixin, viewsets.ModelViewSet):
    queryset = Shift.objects.all()
    serializer_class = ShiftSerializer
    filterset_fields = ['is_active']
    permission_entity = 'hr.shifts'
    role_access = SETUP_ACCESS

    @transaction.atomic
    def perform_create(self, serializer):
        self._one_default(serializer.save())

    @transaction.atomic
    def perform_update(self, serializer):
        self._one_default(serializer.save())

    @staticmethod
    def _one_default(shift):
        if shift.is_default:
            Shift.objects.filter(is_default=True).exclude(id=shift.id).update(is_default=False)


class HolidayViewSet(viewsets.ModelViewSet):
    queryset = Holiday.objects.all()
    serializer_class = HolidaySerializer
    filterset_fields = {'date': ['exact', 'gte', 'lte', 'year']}
    permission_entity = 'hr.holidays'
    role_access = SETUP_ACCESS


class LeaveTypeViewSet(RetireMixin, viewsets.ModelViewSet):
    queryset = LeaveType.objects.all()
    serializer_class = LeaveTypeSerializer
    filterset_fields = ['is_active', 'is_paid']
    permission_entity = 'hr.leave_types'
    role_access = SETUP_ACCESS
