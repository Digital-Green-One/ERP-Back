from django.db.models import Count
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from ..attendance import AttendanceService
from ..models import Employee
from ..serializers import MonthSerializer


def _month(request):
    query = MonthSerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    month = query.validated_data.get('month') or timezone.localdate().strftime('%Y-%m')
    year, number = (int(x) for x in month.split('-'))
    return year, number, query.validated_data


class AttendanceSummaryView(APIView):
    """Per employee for a month: days present, late, absent, on leave, off; late minutes; hours worked."""
    permission_entity = 'hr.attendance_summary'
    role_access = {'read': ['hr', 'supervisor']}

    def get(self, request):
        year, month, q = _month(request)
        return Response(AttendanceService.month_summary(year, month, q.get('department'), q.get('warehouse')))


class HeadcountView(APIView):
    """Active employees by department, site, job title and employment type."""
    permission_entity = 'hr.headcount'
    role_access = {'read': ['hr']}

    def get(self, request):
        active = Employee.objects.filter(status='active')
        group = lambda field: list(active.values(field).annotate(count=Count('id')).order_by('-count'))
        return Response({
            'active': active.count(),
            'left_this_year': Employee.objects.exclude(status='active').filter(
                exit_date__year=timezone.localdate().year).count(),
            'by_department': group('department__name'),
            'by_site': group('warehouse__name'),
            'by_designation': group('designation__name'),
            'by_employment_type': group('employment_type'),
        })
