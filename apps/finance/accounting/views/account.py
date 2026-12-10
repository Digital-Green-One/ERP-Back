from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from ..selectors import statements
from ..models import Account, AccountMapping
from ..serializers import AccountMappingSerializer, AccountSerializer
from ..services import DEFAULT_CODES, ChartService
from .base import ACCOUNTING_ACCESS, period


class AccountViewSet(viewsets.ModelViewSet):
    """Chart of accounts. Delete = retire once an account has entries; system accounts stay."""
    queryset = Account.objects.select_related('parent')
    serializer_class = AccountSerializer
    filterset_fields = ['type', 'is_active', 'parent', 'is_system']
    search_fields = ['code', 'name']
    pagination_class = None   # the chart is small and read whole
    permission_entity = 'accounting.accounts'
    role_access = ACCOUNTING_ACCESS

    def perform_destroy(self, instance):
        if instance.is_system:
            raise ValueError(f"{instance.code} is used by automatic posting and cannot be removed.")
        if instance.lines.exists() or instance.children.exists():
            instance.is_active = False
            instance.save(update_fields=['is_active', 'updated_at'])
        else:
            instance.delete()

    @action(detail=True, methods=['get'])
    def ledger(self, request, pk=None):
        """This account's entries in a period, with opening, running and closing balance."""
        date_from, date_to = period(request)
        return Response(statements.account_ledger(self.get_object(), date_from, date_to))


class AccountMappingView(APIView):
    """Which account automatic posting uses for each purpose. PATCH {"key": …, "account": <id>}."""
    permission_entity = 'accounting.mappings'
    role_access = ACCOUNTING_ACCESS

    def get(self, request):
        for key in DEFAULT_CODES:          # list every standard purpose, even before its first use
            ChartService.get(key)
        return Response(AccountMappingSerializer(AccountMapping.objects.select_related('account'), many=True).data)

    @transaction.atomic
    def patch(self, request):
        mapping = get_object_or_404(AccountMapping, key=request.data.get('key', ''))
        serializer = AccountMappingSerializer(mapping, data={'account': request.data.get('account')}, partial=True)
        serializer.is_valid(raise_exception=True)
        account = serializer.validated_data['account']
        if account.type != mapping.account.type:
            raise ValueError(f"Choose a {mapping.account.get_type_display().lower()} account.")
        serializer.save()
        return Response(serializer.data)
