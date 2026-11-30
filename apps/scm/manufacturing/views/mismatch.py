from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import ProductionMismatch
from ..serializers import ProductionMismatchSerializer, ResolveMismatchSerializer
from .base import SUPERVISORS


class ProductionMismatchViewSet(viewsets.ReadOnlyModelViewSet):
    """Mismatch log: manual entries, bulk entries without scans, count differences, bad scans."""
    queryset = ProductionMismatch.objects.select_related(
        'run', 'batch', 'machine', 'operator', 'product'
    ).all()
    serializer_class = ProductionMismatchSerializer
    filterset_fields = ['type', 'is_resolved', 'machine', 'operator', 'product']
    permission_entity = 'manufacturing.mismatches'
    role_access = {'read': ['supervisor', 'accountant', 'warehouse'], 'write': SUPERVISORS}

    @action(detail=True, methods=['post'])
    def resolve(self, request, pk=None):
        mismatch = self.get_object()
        serializer = ResolveMismatchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        mismatch.is_resolved = True
        mismatch.resolved_by = request.user
        mismatch.resolved_at = timezone.now()
        mismatch.resolution_note = serializer.validated_data['resolution_note']
        mismatch.save(update_fields=['is_resolved', 'resolved_by', 'resolved_at', 'resolution_note', 'updated_at'])
        return Response(ProductionMismatchSerializer(mismatch).data)
