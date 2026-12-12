from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import FiscalYear


class FiscalYearSerializer(ModelSerializer):
    closed_by_name = serializers.CharField(source='closed_by.full_name', read_only=True, default=None)
    closing_entry_number = serializers.CharField(source='closing_entry.entry_number', read_only=True, default=None)

    class Meta:
        model = FiscalYear
        fields = ['id', 'name', 'start_date', 'end_date', 'is_closed', 'closed_at', 'closed_by', 'closed_by_name',
                  'closing_entry', 'closing_entry_number', 'created_at']
        read_only_fields = ['is_closed', 'closed_at', 'closed_by', 'closing_entry']
