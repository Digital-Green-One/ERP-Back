from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from ..selectors import headcount
from ..serializers import MonthSerializer
from ..services import AttendanceService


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
        return Response(headcount())
