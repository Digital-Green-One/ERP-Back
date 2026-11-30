import django_filters

from .models import PurchaseOrder


class PurchaseOrderFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    date_to = django_filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    product = django_filters.UUIDFilter(method='filter_product')
    # placed=true: orders sent to the supplier (what the reports count) — not drafts or cancelled
    placed = django_filters.BooleanFilter(method='filter_placed')
    has_balance = django_filters.BooleanFilter(method='filter_has_balance')

    class Meta:
        model = PurchaseOrder
        fields = ['status', 'payment_status', 'supplier', 'warehouse']

    def filter_product(self, queryset, name, value):
        return queryset.filter(items__product_id=value).distinct()

    def filter_placed(self, queryset, name, value):
        excluded = queryset.filter(status__in=['draft', 'cancelled'])
        return queryset.exclude(id__in=excluded) if value else excluded

    def filter_has_balance(self, queryset, name, value):
        return queryset.filter(balance__gt=0) if value else queryset.filter(balance__lte=0)
