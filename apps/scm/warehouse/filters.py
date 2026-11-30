import django_filters

from .models import StockAdjustment


class StockAdjustmentFilter(django_filters.FilterSet):
    # adjusted_at is a date and time; the register is read by day
    date_from = django_filters.DateFilter(field_name='adjusted_at', lookup_expr='date__gte')
    date_to = django_filters.DateFilter(field_name='adjusted_at', lookup_expr='date__lte')

    class Meta:
        model = StockAdjustment
        fields = ['warehouse', 'reason']
