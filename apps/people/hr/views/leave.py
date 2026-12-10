from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..services import LeaveService
from ..models import LeaveRequest
from ..serializers import DecisionSerializer, LeaveRequestCreateSerializer, LeaveRequestSerializer


HR_ACCESS = {'read': ['hr'], 'write': ['hr']}


class LeaveRequestViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    queryset = LeaveRequest.objects.select_related('employee', 'leave_type', 'decided_by')
    serializer_class = LeaveRequestSerializer
    filterset_fields = {'status': ['exact'], 'employee': ['exact'], 'leave_type': ['exact'],
                        'start_date': ['gte', 'lte'], 'employee__department': ['exact']}
    search_fields = ['employee__employee_code', 'employee__first_name', 'employee__last_name', 'reason']
    permission_entity = 'hr.leave_requests'
    role_access = HR_ACCESS

    def create(self, request, *args, **kwargs):
        serializer = LeaveRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        if 'employee' not in d:
            raise ValueError('Choose the employee.')
        leave = LeaveService.request(d['employee'], d['leave_type'], d['start_date'], d['end_date'], d['reason'],
                                     request.user)
        return Response(LeaveRequestSerializer(leave).data, status=status.HTTP_201_CREATED)

    def _decide(self, request, decide):
        serializer = DecisionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        leave = decide(self.get_object().id, request.user, serializer.validated_data['note'])
        return Response(LeaveRequestSerializer(leave).data)

    @action(detail=True, methods=['post'])
    def approve(self, request, pk=None):
        return self._decide(request, LeaveService.approve)

    @action(detail=True, methods=['post'])
    def reject(self, request, pk=None):
        return self._decide(request, LeaveService.reject)

    @action(detail=True, methods=['post'])
    def cancel(self, request, pk=None):
        return self._decide(request, LeaveService.cancel)
