from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.core.accounts.models import User
from common.permissions import AccessPermission, has_perm
from ..models import Machine, ProductionRun
from ..serializers import (
    ProductionRunSerializer, StartRunSerializer, ScanSerializer, ManualEntrySerializer, CloseRunSerializer,
    ProductionScanSerializer,
)
from ..services import ProductionService
from .base import PRODUCTION_READ, SUPERVISORS


class CanRecordScan(BasePermission):
    """Logged-in operator/supervisor, or a scanner device sending its machine's X-Machine-Key."""

    def has_permission(self, request, view):
        key = request.headers.get('X-Machine-Key')
        if key:
            machine = Machine.objects.filter(api_key=key, is_active=True).first()
            if machine:
                request.scan_machine = machine
                return True
            return False
        return AccessPermission().has_permission(request, view)


class ProductionRunViewSet(viewsets.ReadOnlyModelViewSet):
    """Machine production runs: start → scan (+1 each) → close."""
    queryset = ProductionRun.objects.select_related('machine', 'operator', 'product', 'batch').all()
    serializer_class = ProductionRunSerializer
    filterset_fields = ['status', 'machine', 'operator', 'product', 'warehouse']
    search_fields = ['run_number', 'machine__code']
    permission_entity = 'manufacturing.runs'
    role_access = {'read': PRODUCTION_READ, 'write': ['operator', 'supervisor']}
    action_role_access = {'manual_entry': SUPERVISORS}

    def get_permissions(self):
        if self.action == 'scan':
            return [CanRecordScan()]
        return super().get_permissions()

    @action(detail=False, methods=['post'])
    def start(self, request):
        serializer = StartRunSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        operator_id = data.pop('operator_id', None)
        operator = User.objects.get(id=operator_id) if operator_id else request.user
        run = ProductionService.start_run(operator=operator, user=request.user, **data)
        return Response(ProductionRunSerializer(run).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'])
    def scan(self, request):
        """
        Machine finished one piece: scan its barcode/QR → production count +1, finished stock +1.
        Body: {"run_id"} or {"machine_code"} plus "code" (product barcode) and optional unique "serial".
        """
        serializer = ScanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        machine = getattr(request, 'scan_machine', None)
        if machine is None and data.get('machine_code'):
            machine = Machine.objects.get(code=data['machine_code'])
        if machine is None and not data.get('run_id'):
            return Response({'error': 'Send run_id or machine_code.'}, status=400)

        user = request.user if request.user and request.user.is_authenticated else None
        result = ProductionService.record_scan(
            code=data['code'], serial=data.get('serial') or None,
            run_id=None if getattr(request, 'scan_machine', None) else data.get('run_id'),
            machine=machine, user=user,
        )
        body = {
            'accepted': result['accepted'],
            'run': ProductionRunSerializer(result['run']).data,
        }
        if not result['accepted']:
            body.update(reason=result['reason'], mismatch_id=result['mismatch_id'])
            return Response(body, status=status.HTTP_409_CONFLICT)
        return Response(body, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'], url_path='manual-entry')
    def manual_entry(self, request, pk=None):
        """Supervisor adds pieces the operator forgot to scan (logged as a mismatch)."""
        serializer = ManualEntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        scan, run = ProductionService.manual_entry(
            self.get_object().id, serializer.validated_data['quantity'],
            serializer.validated_data['reason'], request.user,
        )
        return Response({
            'scan': ProductionScanSerializer(scan).data,
            'run': ProductionRunSerializer(run).data,
        }, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['post'])
    def close(self, request, pk=None):
        run = self.get_object()
        if run.operator_id != request.user.id and not (
            has_perm(request.user, 'manufacturing.runs.close_any')
        ):
            return Response({'error': 'Only the operator or a supervisor can close this run.'}, status=403)
        serializer = CloseRunSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        run = ProductionService.close_run(
            run.id, request.user,
            counted_quantity=serializer.validated_data.get('counted_quantity'),
            notes=serializer.validated_data['notes'],
        )
        return Response(ProductionRunSerializer(run).data)

    @action(detail=True, methods=['get'])
    def scans(self, request, pk=None):
        run = self.get_object()
        page = self.paginate_queryset(run.scans.select_related('machine', 'operator'))
        return self.get_paginated_response(ProductionScanSerializer(page, many=True).data)
