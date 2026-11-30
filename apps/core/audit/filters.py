import django_filters

from .models import AuditLog, ChangeLog


class AuditLogFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    date_to = django_filters.DateFilter(field_name='created_at', lookup_expr='date__lte')
    # exact moments: ?time_from=2026-10-05T09:00&time_to=2026-10-05T18:30
    time_from = django_filters.IsoDateTimeFilter(field_name='created_at', lookup_expr='gte')
    time_to = django_filters.IsoDateTimeFilter(field_name='created_at', lookup_expr='lte')
    # result=ok (2xx/3xx) | failed (4xx/5xx) | denied (401/403)
    result = django_filters.ChoiceFilter(choices=[('ok', 'ok'), ('failed', 'failed'), ('denied', 'denied')],
                                         method='filter_result')
    path = django_filters.CharFilter(field_name='path', lookup_expr='icontains')
    ip_address = django_filters.CharFilter(field_name='ip_address', lookup_expr='startswith')

    class Meta:
        model = AuditLog
        fields = ['user', 'user_type', 'action', 'entity_type', 'entity_id', 'method', 'status_code']

    def filter_result(self, queryset, name, value):
        if value == 'ok':
            return queryset.filter(status_code__lt=400)
        if value == 'denied':
            return queryset.filter(status_code__in=[401, 403])
        return queryset.filter(status_code__gte=400)


class ChangeLogFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(field_name='created_at', lookup_expr='date__gte')
    date_to = django_filters.DateFilter(field_name='created_at', lookup_expr='date__lte')

    class Meta:
        model = ChangeLog
        fields = ['entity_type', 'entity_id', 'action', 'user']
