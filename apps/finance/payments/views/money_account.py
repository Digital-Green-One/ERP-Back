from django.db import transaction
from rest_framework import viewsets

from common.events import publish
from common.permissions import ANY_EMPLOYEE
from ..models import MoneyAccount
from ..serializers import MoneyAccountSerializer


class MoneyAccountViewSet(viewsets.ModelViewSet):
    """
    Cash drawers, bank accounts and mobile wallets. Every payment lands in one of them.
    Delete = retire (is_active false): accounts with payments are history and stay.
    """
    queryset = MoneyAccount.objects.select_related('warehouse')
    serializer_class = MoneyAccountSerializer
    filterset_fields = ['type', 'warehouse', 'is_active']
    search_fields = ['code', 'name', 'bank_name', 'account_number']
    permission_entity = 'finance.money_accounts'
    role_access = {'read': [ANY_EMPLOYEE], 'write': ['accountant']}

    @transaction.atomic
    def perform_create(self, serializer):
        account = serializer.save()
        self._one_default(account)
        publish('finance.money_account_saved', account=account)

    @transaction.atomic
    def perform_update(self, serializer):
        account = serializer.save()
        self._one_default(account)
        publish('finance.money_account_saved', account=account)

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.is_default = False
        instance.save(update_fields=['is_active', 'is_default', 'updated_at'])

    @staticmethod
    def _one_default(account):
        """Only one default account per type."""
        if account.is_default:
            MoneyAccount.objects.filter(type=account.type, is_default=True).exclude(id=account.id).update(
                is_default=False)
