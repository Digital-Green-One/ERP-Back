from django.contrib.auth import get_user_model
from rest_framework import generics, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from common.permissions import IsAdmin
from ..filters import AuditLogFilter
from ..models import AuditLog
from ..serializers import AuditLogSerializer


User = get_user_model()


def visible_to(user, logs):
    """Platform admins' actions (superusers) are the platform's, not the company's: only platform admins see them."""
    return logs if user.is_superuser else logs.exclude(user__is_superuser=True)


class MyActivityView(generics.ListAPIView):
    """My own login history and actions."""
    serializer_class = AuditLogSerializer
    permission_classes = [IsAuthenticated]
    filterset_class = AuditLogFilter

    def get_queryset(self):
        return AuditLog.objects.filter(user=self.request.user).select_related('user')


class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """All activity of employees, customers and vendors (admin only)."""
    queryset = AuditLog.objects.select_related('user').all()
    serializer_class = AuditLogSerializer
    permission_classes = [IsAuthenticated, IsAdmin]
    filterset_class = AuditLogFilter
    search_fields = ['user__email', 'user__first_name', 'user__last_name', 'entity_id', 'path', 'ip_address']

    def get_queryset(self):
        return visible_to(self.request.user, super().get_queryset())

    @action(detail=False, methods=['get'], url_path='filter-options')
    def filter_options(self, request):
        """Values for the filter dropdowns: actions, record types, methods, user types, users seen in the log."""
        # order_by() drops the default "-created_at" ordering, otherwise DISTINCT also takes the
        # timestamp into account and returns every value many times
        logs = visible_to(request.user, AuditLog.objects.order_by())
        distinct = lambda field: sorted(v for v in logs.values_list(field, flat=True).distinct() if v)
        users = User.objects.filter(id__in=logs.exclude(user=None).values('user')).order_by('first_name')
        return Response({
            'actions': distinct('action'),
            'entity_types': distinct('entity_type'),
            'methods': distinct('method'),
            'user_types': distinct('user_type'),
            'users': [{'id': str(u.id), 'name': u.full_name or u.email, 'email': u.email} for u in users],
        })


class LogRetentionView(APIView):
    """
    GET: size of the audit / change logs, oldest entry, keep period, rows due for removal (admin).
    POST: remove the rows older than their keep period now (the same as `manage.py prune_logs`).
    """
    permission_classes = [IsAuthenticated, IsAdmin]

    def get(self, request):
        from ..log_retention import status
        return Response(status())

    def post(self, request):
        from ..log_retention import prune, status
        deleted = prune()
        return Response({'deleted': deleted, **status()})
