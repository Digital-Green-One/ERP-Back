from rest_framework.response import Response
from rest_framework.views import APIView

from ..selectors import payroll_summary


class PayrollSummaryView(APIView):
    """Payroll totals per month (last 12 runs), and the latest month by department."""
    permission_entity = 'payroll.summary'
    role_access = {'read': ['hr', 'accountant']}

    def get(self, request):
        return Response(payroll_summary())
