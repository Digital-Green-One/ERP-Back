from rest_framework import viewsets
from rest_framework.permissions import IsAuthenticated

from common.permissions import IsAdmin
from ..filters import ChangeLogFilter
from ..models import ChangeLog
from ..serializers import ChangeLogSerializer


class ChangeLogViewSet(viewsets.ReadOnlyModelViewSet):
    """
    What changed on major records, field by field, and who changed it (admin only).
    ?entity_type=products.Product&entity_id=<id> gives one record's history.
    """
    queryset = ChangeLog.objects.select_related('user').all()
    serializer_class = ChangeLogSerializer
    permission_classes = [IsAuthenticated, IsAdmin]
    filterset_class = ChangeLogFilter
    search_fields = ['entity_label', 'entity_id', 'user__email', 'user__first_name', 'user__last_name']
