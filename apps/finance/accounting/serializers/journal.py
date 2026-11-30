from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Account, JournalEntry, JournalLine


class JournalLineSerializer(ModelSerializer):
    account_code = serializers.CharField(source='account.code', read_only=True)
    account_name = serializers.CharField(source='account.name', read_only=True)

    class Meta:
        model = JournalLine
        fields = ['id', 'account', 'account_code', 'account_name', 'debit', 'credit', 'description']


class JournalEntrySerializer(ModelSerializer):
    lines = JournalLineSerializer(many=True, read_only=True)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)
    reverses_number = serializers.CharField(source='reverses.entry_number', read_only=True, default=None)
    reversed_by_number = serializers.SerializerMethodField()

    class Meta:
        model = JournalEntry
        fields = ['id', 'entry_number', 'date', 'description', 'reference', 'source_type', 'source_id', 'event',
                  'is_manual', 'reverses', 'reverses_number', 'reversed_by_number', 'lines',
                  'created_by', 'created_by_name', 'created_at']
        read_only_fields = fields

    def get_reversed_by_number(self, entry):
        reversal = getattr(entry, 'reversed_by', None)
        return reversal.entry_number if reversal else None


class ManualLineSerializer(serializers.Serializer):
    account = serializers.PrimaryKeyRelatedField(queryset=Account.objects.all())
    debit = serializers.DecimalField(max_digits=15, decimal_places=2, min_value=0, default=0)
    credit = serializers.DecimalField(max_digits=15, decimal_places=2, min_value=0, default=0)
    description = serializers.CharField(required=False, default='', allow_blank=True)


class ManualEntrySerializer(serializers.Serializer):
    date = serializers.DateField(required=False)
    description = serializers.CharField(max_length=300)
    reference = serializers.CharField(required=False, default='', allow_blank=True)
    lines = ManualLineSerializer(many=True)

    def validate_lines(self, lines):
        if len(lines) < 2:
            raise serializers.ValidationError('A journal entry needs at least two lines.')
        for line in lines:
            if line['debit'] and line['credit']:
                raise serializers.ValidationError('Each line is either a debit or a credit, not both.')
        return lines


class ReverseSerializer(serializers.Serializer):
    date = serializers.DateField(required=False)
    description = serializers.CharField(required=False, default='', allow_blank=True)
