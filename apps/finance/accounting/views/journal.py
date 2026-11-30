from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from ..models import JournalEntry
from ..serializers import JournalEntrySerializer, ManualEntrySerializer, ReverseSerializer
from ..services import JournalService
from .base import ACCOUNTING_ACCESS


class JournalEntryViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """
    Journal entries. Automatic ones come from business events; manual ones (owner's capital, depreciation,
    corrections) are created here and can be reversed. Nothing is ever edited or deleted.
    """
    queryset = (JournalEntry.objects.select_related('created_by', 'reverses', 'reversed_by')
                .prefetch_related('lines__account'))
    serializer_class = JournalEntrySerializer
    filterset_fields = {'date': ['exact', 'gte', 'lte'], 'source_type': ['exact'], 'is_manual': ['exact'],
                        'lines__account': ['exact']}
    search_fields = ['entry_number', 'reference', 'description']
    permission_entity = 'accounting.journal'
    role_access = ACCOUNTING_ACCESS

    def get_queryset(self):
        return super().get_queryset().distinct()

    def create(self, request, *args, **kwargs):
        serializer = ManualEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        entry = JournalService.post(
            data.get('date'), data['description'],
            [(l['account'], l['debit'], l['credit'], l['description']) for l in data['lines']],
            reference=data['reference'], user=request.user, is_manual=True,
        )
        if entry is None:
            raise ValueError('The entry has no amounts.')
        return Response(JournalEntrySerializer(entry).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def reverse(self, request, pk=None):
        entry = self.get_object()
        if not entry.is_manual:
            raise ValueError('Automatic entries follow their business record: cancel, return or void that instead.')
        serializer = ReverseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reversal = JournalService.reverse(entry, request.user, serializer.validated_data.get('date'),
                                          serializer.validated_data['description'])
        return Response(JournalEntrySerializer(reversal).data, status=status.HTTP_201_CREATED)
