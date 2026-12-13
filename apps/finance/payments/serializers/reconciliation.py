from rest_framework import serializers
from common.serializers import ModelSerializer

from apps.finance.accounting.models import JournalLine
from apps.finance.payments.models import MoneyAccount
from ..models import BankStatementLine


class BankStatementLineSerializer(ModelSerializer):
    money_account_name = serializers.CharField(source='money_account.name', read_only=True)
    is_matched = serializers.BooleanField(read_only=True)
    entry_number = serializers.CharField(source='journal_line.entry.entry_number', read_only=True, default=None)

    class Meta:
        model = BankStatementLine
        fields = ['id', 'money_account', 'money_account_name', 'date', 'description', 'reference', 'amount',
                  'journal_line', 'entry_number', 'is_matched', 'created_at']
        read_only_fields = fields


class StatementImportSerializer(serializers.Serializer):
    money_account = serializers.PrimaryKeyRelatedField(queryset=MoneyAccount.objects.all())
    file = serializers.FileField()


class MatchSerializer(serializers.Serializer):
    journal_line = serializers.PrimaryKeyRelatedField(queryset=JournalLine.objects.all())


class ReconciliationQuerySerializer(serializers.Serializer):
    money_account = serializers.PrimaryKeyRelatedField(queryset=MoneyAccount.objects.all())
    as_of = serializers.DateField(required=False)
