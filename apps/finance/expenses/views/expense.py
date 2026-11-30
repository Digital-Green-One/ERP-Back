from datetime import timedelta

from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import Expense
from ..serializers import (
    ExpenseCreateSerializer, ExpenseReportQuerySerializer, ExpenseSerializer, ExpenseVoidSerializer,
)
from ..services import ExpenseService


EXPENSE_ACCESS = {'read': ['accountant'], 'write': ['accountant']}


class ExpenseViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Expenses are permanent; a wrong one is voided (POST /expenses/<id>/void/ {"reason"})."""
    queryset = Expense.objects.select_related('category', 'money_account', 'warehouse', 'payment',
                                              'created_by', 'voided_by', 'purchase_order')
    serializer_class = ExpenseSerializer
    filterset_fields = {
        'category': ['exact'], 'warehouse': ['exact'], 'money_account': ['exact'], 'method': ['exact'],
        'status': ['exact'], 'purchase_order': ['exact'], 'date': ['exact', 'gte', 'lte'],
    }
    search_fields = ['expense_number', 'payee', 'reference', 'notes', 'category__name']
    permission_entity = 'expenses.expenses'
    role_access = EXPENSE_ACCESS

    def create(self, request, *args, **kwargs):
        serializer = ExpenseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        expense = ExpenseService.create(
            data['category'], data['amount'], data['method'], request.user,
            date=data.get('date'), warehouse_id=data.get('warehouse'), money_account_id=data.get('money_account'),
            payee=data['payee'], reference=data['reference'], notes=data['notes'],
            purchase_order_id=data.get('purchase_order'),
        )
        return Response(ExpenseSerializer(expense).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def void(self, request, pk=None):
        serializer = ExpenseVoidSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        expense = ExpenseService.void(self.get_object().id, request.user, serializer.validated_data['reason'])
        return Response(ExpenseSerializer(expense).data)


class ExpenseReportView(APIView):
    """Expenses in a period, grouped by category / day / warehouse / payee / method (default: last 30 days)."""
    permission_entity = 'expenses.report'
    role_access = {'read': ['accountant']}

    def get(self, request):
        today = timezone.localdate()
        params = {'date_from': str(today - timedelta(days=29)), 'date_to': str(today), **request.query_params.dict()}
        query = ExpenseReportQuerySerializer(data=params)
        query.is_valid(raise_exception=True)
        q = query.validated_data
        return Response(ExpenseService.report(q['date_from'], q['date_to'], q['group_by'], q.get('warehouse')))
