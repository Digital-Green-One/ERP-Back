from datetime import timedelta

from django.utils import timezone

from ..serializers import PeriodSerializer


ACCOUNTING_ACCESS = {'read': ['accountant'], 'write': ['accountant']}


def period(request, default_days=30):
    """date_from / date_to from the query string; defaults: the last 30 days up to today."""
    query = PeriodSerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    date_to = query.validated_data.get('date_to') or timezone.localdate()
    date_from = query.validated_data.get('date_from') or date_to - timedelta(days=default_days - 1)
    if date_from > date_to:
        raise ValueError('date_from must be on or before date_to.')
    return date_from, date_to
