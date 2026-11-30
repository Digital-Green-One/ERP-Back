from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..attendance import AttendanceService
from ..models import Attendance
from ..serializers import AttendanceMarkSerializer, AttendanceSerializer, CheckSerializer, DaySerializer


ATTENDANCE_ACCESS = {'read': ['hr', 'supervisor'], 'write': ['hr', 'supervisor']}


class AttendanceViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Daily attendance. Most rows come from check-ins (production run, the employee's own button);
    HR corrects with /mark/ and fills the rest of a day with /close-day/.
    """
    queryset = Attendance.objects.select_related('employee__department', 'shift')
    serializer_class = AttendanceSerializer
    filterset_fields = {'date': ['exact', 'gte', 'lte'], 'employee': ['exact'], 'status': ['exact'],
                        'source': ['exact'], 'employee__department': ['exact'], 'employee__warehouse': ['exact']}
    search_fields = ['employee__employee_code', 'employee__first_name', 'employee__last_name']
    permission_entity = 'hr.attendance'
    role_access = ATTENDANCE_ACCESS

    @action(detail=False, methods=['post'])
    def mark(self, request):
        serializer = AttendanceMarkSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        row = AttendanceService.mark(d['employee'], d['date'], d['status'], request.user, d['note'],
                                     d.get('check_in'), d.get('check_out'))
        return Response(AttendanceSerializer(row).data)

    @action(detail=False, methods=['post'], url_path='check-in')
    def check_in(self, request):
        serializer = CheckSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        row = AttendanceService.check_in(serializer.validated_data['employee'], source='manual', user=request.user)
        return Response(AttendanceSerializer(row).data)

    @action(detail=False, methods=['post'], url_path='check-out')
    def check_out(self, request):
        serializer = CheckSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        row = AttendanceService.check_out(serializer.validated_data['employee'], user=request.user)
        return Response(AttendanceSerializer(row).data)

    @action(detail=False, methods=['post'], url_path='close-day')
    def close_day(self, request):
        serializer = DaySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(AttendanceService.close_day(serializer.validated_data['date'], request.user))
