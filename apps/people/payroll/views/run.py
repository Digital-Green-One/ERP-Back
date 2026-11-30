from datetime import date

from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import PayrollRun, Payslip
from ..serializers import (
    LineCreateSerializer, PaySerializer, PayrollRunSerializer, PayslipSerializer, RunCreateSerializer,
)
from ..services import PayrollService
from .base import MONEY_ACCESS, PAYROLL_ACCESS


class PayrollRunViewSet(mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.ReadOnlyModelViewSet):
    """A month's payroll: POST {month: YYYY-MM} → recalculate → approve → pay."""
    queryset = PayrollRun.objects.select_related('approved_by')
    serializer_class = PayrollRunSerializer
    filterset_fields = ['status']
    permission_entity = 'payroll.runs'
    role_access = PAYROLL_ACCESS
    action_role_access = {'approve': MONEY_ACCESS, 'pay': MONEY_ACCESS}

    def create(self, request, *args, **kwargs):
        serializer = RunCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        year, month = (int(x) for x in serializer.validated_data['month'].split('-'))
        run = PayrollService.create_run(date(year, month, 1), request.user)
        return Response(PayrollRunSerializer(run).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        PayrollService.delete_run(instance.id)

    @action(detail=True, methods=['post'])
    def recalculate(self, request, pk=None):
        return Response(PayrollRunSerializer(PayrollService.compute(self.get_object().id)).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return Response(PayrollRunSerializer(PayrollService.approve(self.get_object().id, request.user)).data)

    @action(detail=True, methods=['post'])
    def pay(self, request, pk=None):
        serializer = PaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        run = PayrollService.pay(self.get_object().id, request.user, d.get('payslips'), d.get('method'),
                                 d.get('money_account'))
        return Response(PayrollRunSerializer(run).data)


class PayslipViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = (Payslip.objects.select_related('run', 'employee__department', 'employee__designation', 'payment')
                .prefetch_related('lines'))
    serializer_class = PayslipSerializer
    filterset_fields = ['run', 'employee', 'status']
    search_fields = ['employee__employee_code', 'employee__first_name', 'employee__last_name']
    permission_entity = 'payroll.payslips'
    role_access = PAYROLL_ACCESS

    @action(detail=True, methods=['post'], url_path='lines')
    def add_line(self, request, pk=None):
        """A bonus / fine / correction on a draft payslip."""
        serializer = LineCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        slip = PayrollService.add_line(self.get_object().id, d['kind'], d['name'], d['amount'], d['code'])
        return Response(PayslipSerializer(Payslip.objects.get(id=slip.id)).data)

    @action(detail=True, methods=['delete'], url_path=r'lines/(?P<line_id>\d+)')
    def remove_line(self, request, pk=None, line_id=None):
        self.get_object()
        slip = PayrollService.remove_line(int(line_id))
        return Response(PayslipSerializer(Payslip.objects.get(id=slip.id)).data)
