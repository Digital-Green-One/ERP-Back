import django_filters

from .models import SalesOrder, SalesReturn, CustomerLedger


class SalesOrderFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    date_to = django_filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    has_due = django_filters.BooleanFilter(field_name='balance', lookup_expr='gt', method='filter_has_due')
    product = django_filters.UUIDFilter(method='filter_product')
    # sold=true: only real sales (what the reports count) — not drafts or cancelled orders
    sold = django_filters.BooleanFilter(method='filter_sold')

    class Meta:
        model = SalesOrder
        fields = ['status', 'payment_status', 'order_type', 'customer', 'warehouse', 'channel',
                  'created_by']

    def filter_has_due(self, queryset, name, value):
        return queryset.filter(balance__gt=0) if value else queryset.filter(balance__lte=0)

    def filter_product(self, queryset, name, value):
        return queryset.filter(items__product_id=value).distinct()

    def filter_sold(self, queryset, name, value):
        excluded = queryset.filter(status__in=['draft', 'cancelled'])
        return queryset.exclude(id__in=excluded) if value else excluded


class SalesReturnFilter(django_filters.FilterSet):
    # the register is read by day: returned_at is a date and time, so these take a plain date
    date_from = django_filters.DateFilter(field_name='returned_at', lookup_expr='date__gte')
    date_to = django_filters.DateFilter(field_name='returned_at', lookup_expr='date__lte')

    class Meta:
        model = SalesReturn
        fields = ['sales_order', 'warehouse', 'refund_method', 'return_type']


class CustomerLedgerFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name='date', lookup_expr='gte')
    date_to = django_filters.DateFilter(field_name='date', lookup_expr='lte')

    class Meta:
        model = CustomerLedger
        fields = ['customer', 'entry_type', 'sales_order']
