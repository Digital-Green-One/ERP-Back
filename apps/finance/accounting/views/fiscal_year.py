from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import FiscalYear
from ..serializers import FiscalYearSerializer
from ..services.fiscal_year import FiscalYearService
from .base import ACCOUNTING_ACCESS


class FiscalYearViewSet(mixins.CreateModelMixin, mixins.DestroyModelMixin, viewsets.ReadOnlyModelViewSet):
    """
    Financial years. `close` (oldest open year first, after the year has ended) posts the closing entry that moves
    the year's profit to retained earnings and locks the books up to its last day; `reopen` undoes that.
    """
    queryset = FiscalYear.objects.select_related('closed_by', 'closing_entry')
    serializer_class = FiscalYearSerializer
    filterset_fields = ['is_closed']
    permission_entity = 'accounting.fiscal_years'
    role_access = ACCOUNTING_ACCESS

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        year = FiscalYearService.create(data['name'], data['start_date'], data['end_date'])
        return Response(self.get_serializer(year).data, status=status.HTTP_201_CREATED)

    def perform_destroy(self, instance):
        FiscalYearService.delete(instance)

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        return Response(self.get_serializer(FiscalYearService.close(self.get_object(), request.user)).data)

    @action(detail=True, methods=['post'])
    def reopen(self, request, pk=None):
        return Response(self.get_serializer(FiscalYearService.reopen(self.get_object(), request.user)).data)
