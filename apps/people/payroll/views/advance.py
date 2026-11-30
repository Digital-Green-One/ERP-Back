from rest_framework import mixins, status, viewsets
from rest_framework.response import Response

from ..models import SalaryAdvance
from ..serializers import AdvanceCreateSerializer, SalaryAdvanceSerializer
from ..services import AdvanceService
from .base import MONEY_ACCESS


class SalaryAdvanceViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Advances are paid out when created and taken back from payslips."""
    queryset = SalaryAdvance.objects.select_related('employee', 'payment')
    serializer_class = SalaryAdvanceSerializer
    filterset_fields = ['employee', 'status']
    search_fields = ['advance_number', 'employee__employee_code', 'employee__first_name', 'employee__last_name']
    permission_entity = 'payroll.advances'
    role_access = {'read': ['hr', 'accountant'], 'write': MONEY_ACCESS}

    def create(self, request, *args, **kwargs):
        serializer = AdvanceCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        advance = AdvanceService.give(d['employee'], d['amount'], d['monthly_deduction'], d['method'], request.user,
                                      d['reason'], d.get('money_account'), d.get('date'))
        return Response(SalaryAdvanceSerializer(advance).data, status=status.HTTP_201_CREATED)
