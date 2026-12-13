from datetime import timedelta

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.finance.payments.models import MoneyAccount
from ..serializers import CashBookQuerySerializer
from ..services import TreasuryService
from .base import TREASURY_ACCESS


class BalancesView(APIView):
    """What every money account holds now, with totals per type (cash / bank / mobile)."""
    permission_entity = 'treasury.balances'
    role_access = TREASURY_ACCESS

    def get(self, request):
        return Response(TreasuryService.balances())


class CashBookView(APIView):
    """One account's movements in a period: opening balance, every in / out, running and closing balance.
    ?account=<id>&date_from=YYYY-MM-DD&date_to=YYYY-MM-DD (defaults: the last 30 days)"""
    permission_entity = 'treasury.cash_book'
    role_access = TREASURY_ACCESS

    def get(self, request):
        today = timezone.localdate()
        params = {'date_from': str(today - timedelta(days=29)), 'date_to': str(today), **request.query_params.dict()}
        query = CashBookQuerySerializer(data=params)
        query.is_valid(raise_exception=True)
        account = get_object_or_404(MoneyAccount, id=query.validated_data['account'])
        return Response(TreasuryService.cash_book(
            account, query.validated_data['date_from'], query.validated_data['date_to']))
