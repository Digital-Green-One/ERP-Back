from django.utils import timezone
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..leave import LeaveService
from ..models import Employee
from ..serializers import EmployeeLeaveSerializer, EmployeeSerializer
from ..services import EmployeeService


class EmployeeViewSet(mixins.CreateModelMixin, mixins.UpdateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Employees. Nobody is deleted: they leave (resigned / terminated) and can rejoin."""
    queryset = Employee.objects.select_related('department', 'designation', 'warehouse', 'manager', 'shift', 'user')
    serializer_class = EmployeeSerializer
    filterset_fields = ['status', 'department', 'designation', 'warehouse', 'employment_type', 'manager']
    search_fields = ['employee_code', 'first_name', 'last_name', 'phone', 'email', 'national_id']
    permission_entity = 'hr.employees'
    role_access = {'read': ['hr', 'supervisor'], 'write': ['hr']}

    def perform_create(self, serializer):
        data = dict(serializer.validated_data)
        serializer.instance = EmployeeService.create(**data)

    @action(detail=True, methods=['post'], url_path='leave-company')
    def leave_company(self, request, pk=None):
        serializer = EmployeeLeaveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        employee = EmployeeService.leave_company(self.get_object().id, d['status'], d['exit_date'], d['reason'],
                                                 request.user)
        return Response(EmployeeSerializer(employee).data)

    @action(detail=True, methods=['post'])
    def rejoin(self, request, pk=None):
        return Response(EmployeeSerializer(EmployeeService.rejoin(self.get_object().id, request.user)).data)

    @action(detail=True, methods=['get'], url_path='leave-balances')
    def leave_balances(self, request, pk=None):
        year = int(request.query_params.get('year') or timezone.localdate().year)
        return Response(LeaveService.balances(self.get_object(), year))
