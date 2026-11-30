from rest_framework import viewsets

from ..models import Payslip, PieceRate, SalaryComponent, SalaryStructure
from ..serializers import PieceRateSerializer, SalaryComponentSerializer, SalaryStructureSerializer
from .base import PAYROLL_ACCESS


class SalaryComponentViewSet(viewsets.ModelViewSet):
    """Delete = retire."""
    queryset = SalaryComponent.objects.all()
    serializer_class = SalaryComponentSerializer
    filterset_fields = ['is_active']
    permission_entity = 'payroll.components'
    role_access = PAYROLL_ACCESS

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])


class SalaryStructureViewSet(viewsets.ModelViewSet):
    """Salaries with their allowance lines. A raise = a new structure from a later date (keep the old one)."""
    queryset = SalaryStructure.objects.select_related('employee').prefetch_related('lines__component')
    serializer_class = SalaryStructureSerializer
    filterset_fields = ['employee', 'pay_type']
    search_fields = ['employee__employee_code', 'employee__first_name', 'employee__last_name']
    permission_entity = 'payroll.salaries'
    role_access = PAYROLL_ACCESS

    def perform_destroy(self, instance):
        if Payslip.objects.filter(structure=instance).exists():
            raise ValueError('This salary was already paid on a payslip; add a new one from a later date instead.')
        instance.delete()


class PieceRateViewSet(viewsets.ModelViewSet):
    queryset = PieceRate.objects.select_related('product')
    serializer_class = PieceRateSerializer
    filterset_fields = ['is_active']
    search_fields = ['product__sku', 'product__name']
    permission_entity = 'payroll.piece_rates'
    role_access = PAYROLL_ACCESS
