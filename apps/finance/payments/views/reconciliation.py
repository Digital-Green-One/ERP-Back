from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from ..models import BankStatementLine
from ..serializers import (
    BankStatementLineSerializer, MatchSerializer, ReconciliationQuerySerializer, StatementImportSerializer)
from ..services import BankReconciliationService
from .base import TREASURY_ACCESS


class BankStatementLineViewSet(mixins.RetrieveModelMixin, mixins.ListModelMixin, mixins.DestroyModelMixin,
                               viewsets.GenericViewSet):
    """
    Bank statement lines of bank and wallet accounts. Import a CSV, then match each line to the books
    (automatically on import, or by hand). Matching never posts anything.
    ?money_account=<id>
    """
    queryset = BankStatementLine.objects.select_related('money_account', 'journal_line__entry')
    serializer_class = BankStatementLineSerializer
    filterset_fields = ['money_account', 'date']
    search_fields = ['description', 'reference']
    permission_entity = 'treasury.statement_lines'
    role_access = TREASURY_ACCESS

    def perform_destroy(self, instance):
        BankReconciliationService.delete_line(instance)

    @action(detail=False, methods=['post'], url_path='import', parser_classes=[MultiPartParser, FormParser])
    def import_statement(self, request):
        """CSV columns: date, description, reference and `amount` (money in positive) or `debit` and `credit`."""
        serializer = StatementImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rows = BankReconciliationService.parse_statement(serializer.validated_data['file'].read())
        result = BankReconciliationService.import_statement(serializer.validated_data['money_account'], rows)
        return Response(result, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def match(self, request, pk=None):
        serializer = MatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        line = BankReconciliationService.match(self.get_object(), serializer.validated_data['journal_line'])
        return Response(BankStatementLineSerializer(line).data)

    @action(detail=True, methods=['post'])
    def unmatch(self, request, pk=None):
        return Response(BankStatementLineSerializer(BankReconciliationService.unmatch(self.get_object())).data)


class BankReconciliationView(APIView):
    """One account's books against its statement on a date: both balances, the difference, and the lines that
    do not agree. ?money_account=<id>&as_of=YYYY-MM-DD (default today)"""
    permission_entity = 'treasury.reconciliation'
    role_access = TREASURY_ACCESS

    def get(self, request):
        serializer = ReconciliationQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return Response(BankReconciliationService.status(data['money_account'], data.get('as_of') or timezone.localdate()))

    def post(self, request):
        """Match again, e.g. after postings made after the statement was imported."""
        serializer = ReconciliationQuerySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        matched = BankReconciliationService.auto_match(serializer.validated_data['money_account'])
        return Response({'matched': matched})
