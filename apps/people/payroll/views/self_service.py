from rest_framework.response import Response
from rest_framework.views import APIView

from apps.people.hr.attendance import employee_of
from ..models import Payslip
from ..serializers import PayslipSerializer


class MyPayslipsView(APIView):
    """GET /payroll/me/payslips/: my approved and paid payslips."""
    permission_entity = None   # any staff member: their own data
    role_access = {'read': ['*']}

    def get(self, request):
        employee = employee_of(request.user)
        if employee is None:
            raise ValueError('Your login is not linked to an employee record. Ask HR.')
        slips = (Payslip.objects.filter(employee=employee, status__in=['approved', 'paid'])
                 .select_related('run', 'employee', 'payment').prefetch_related('lines').order_by('-run__month'))
        return Response(PayslipSerializer(slips[:24], many=True).data)
