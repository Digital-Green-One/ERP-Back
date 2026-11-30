from django.db.models import Count
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import ANY_EMPLOYEE
from ..attendance import AttendanceService, employee_of
from ..leave import LeaveService
from ..models import Attendance, LeaveRequest
from ..serializers import (
    AttendanceSerializer, EmployeeSerializer, LeaveRequestCreateSerializer, LeaveRequestSerializer,
)


class MyHRMixin:
    permission_entity = None   # any staff member: their own data
    role_access = {'read': [ANY_EMPLOYEE], 'write': [ANY_EMPLOYEE]}

    def me(self, request):
        employee = employee_of(request.user)
        if employee is None:
            raise ValueError('Your login is not linked to an employee record. Ask HR.')
        return employee


class MyHRView(MyHRMixin, APIView):
    """GET /hr/me/: my record, today's attendance, this month, leave balances and requests."""

    def get(self, request):
        employee = self.me(request)
        today = timezone.localdate()
        today_row = Attendance.objects.filter(employee=employee, date=today).first()
        month = (Attendance.objects.filter(employee=employee, date__year=today.year, date__month=today.month)
                 .values('status').annotate(days=Count('id')))
        return Response({
            'employee': EmployeeSerializer(employee).data,
            'today': AttendanceSerializer(today_row).data if today_row else None,
            'this_month': {r['status']: r['days'] for r in month},
            'leave_balances': LeaveService.balances(employee, today.year),
            'leave_requests': LeaveRequestSerializer(employee.leave_requests.select_related('leave_type')[:20],
                                                     many=True).data,
        })


class MyCheckInView(MyHRMixin, APIView):
    def post(self, request):
        return Response(AttendanceSerializer(AttendanceService.check_in(self.me(request), user=request.user)).data)


class MyCheckOutView(MyHRMixin, APIView):
    def post(self, request):
        return Response(AttendanceSerializer(AttendanceService.check_out(self.me(request), user=request.user)).data)


class MyLeaveRequestView(MyHRMixin, APIView):
    """POST: ask for leave for myself."""

    def post(self, request):
        serializer = LeaveRequestCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        d = serializer.validated_data
        leave = LeaveService.request(self.me(request), d['leave_type'], d['start_date'], d['end_date'],
                                     d['reason'], request.user)
        return Response(LeaveRequestSerializer(leave).data, status=status.HTTP_201_CREATED)


class MyLeaveCancelView(MyHRMixin, APIView):
    """POST: withdraw my own request while it is still pending."""

    def post(self, request, pk):
        leave = LeaveRequest.objects.get(id=pk, employee=self.me(request))
        if leave.status != 'pending':
            raise ValueError('Only a pending request can be withdrawn; ask HR to cancel an approved one.')
        return Response(LeaveRequestSerializer(LeaveService.cancel(leave.id, request.user, 'withdrawn')).data)
