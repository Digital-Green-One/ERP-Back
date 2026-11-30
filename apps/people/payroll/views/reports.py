from django.db.models import Count, Sum
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import PayrollRun


class PayrollSummaryView(APIView):
    """Payroll totals per month (last 12 runs), and the latest month by department."""
    permission_entity = 'payroll.summary'
    role_access = {'read': ['hr', 'accountant']}

    def get(self, request):
        runs = PayrollRun.objects.order_by('-month')[:12]
        latest = runs[0] if runs else None
        by_department = []
        if latest:
            by_department = list(latest.payslips.values('employee__department__name').annotate(
                people=Count('id'), gross=Sum('gross'), deductions=Sum('deductions'), net=Sum('net'),
            ).order_by('employee__department__name'))
        return Response({
            'months': [{'month': r.month.strftime('%Y-%m'), 'run_number': r.run_number, 'status': r.status,
                        'gross': r.total_gross, 'deductions': r.total_deductions, 'net': r.total_net}
                       for r in runs],
            'latest_month': latest.month.strftime('%Y-%m') if latest else None,
            'by_department': by_department,
        })
