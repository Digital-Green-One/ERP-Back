from rest_framework import mixins, status, viewsets
from rest_framework.response import Response

from ..models import MoneyTransfer
from ..serializers import MoneyTransferCreateSerializer, MoneyTransferSerializer
from ..services import TreasuryService
from .base import TREASURY_ACCESS


class MoneyTransferViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Moving money between our own accounts. Permanent: correct a mistake with a transfer back."""
    queryset = MoneyTransfer.objects.select_related('from_account', 'to_account', 'created_by')
    serializer_class = MoneyTransferSerializer
    filterset_fields = ['from_account', 'to_account', 'date']
    search_fields = ['transfer_number', 'reference', 'notes']
    permission_entity = 'treasury.transfers'
    role_access = TREASURY_ACCESS

    def create(self, request, *args, **kwargs):
        serializer = MoneyTransferCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        transfer = TreasuryService.transfer(
            data['from_account'], data['to_account'], data['amount'], request.user,
            date=data.get('date'), reference=data['reference'], notes=data['notes'],
        )
        return Response(MoneyTransferSerializer(transfer).data, status=status.HTTP_201_CREATED)
