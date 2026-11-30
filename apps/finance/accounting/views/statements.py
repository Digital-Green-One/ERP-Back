from rest_framework.response import Response
from rest_framework.views import APIView

from .. import reports
from ..reconciliation import reconcile
from .base import period


class TrialBalanceView(APIView):
    permission_entity = 'accounting.trial_balance'
    role_access = {'read': ['accountant']}

    def get(self, request):
        return Response(reports.trial_balance(period(request)[1]))


class IncomeStatementView(APIView):
    permission_entity = 'accounting.income_statement'
    role_access = {'read': ['accountant']}

    def get(self, request):
        return Response(reports.profit_and_loss(*period(request)))


class BalanceSheetView(APIView):
    permission_entity = 'accounting.balance_sheet'
    role_access = {'read': ['accountant']}

    def get(self, request):
        return Response(reports.balance_sheet(period(request)[1]))


class ReconciliationView(APIView):
    permission_entity = 'accounting.ledger_check'
    role_access = {'read': ['accountant']}

    def get(self, request):
        return Response(reconcile())
