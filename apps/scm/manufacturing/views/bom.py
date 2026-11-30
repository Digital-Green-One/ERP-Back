from decimal import Decimal

from django.db import transaction
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.scm.products.models import Inventory, Product
from apps.scm.warehouse.models import Warehouse
from apps.scm.products.services import InventoryService
from ..models import BillOfMaterials, ProductionCostComponent
from ..serializers import (
    BOMSerializer, BOMCreateSerializer, BOMUpdateSerializer, CostComponentSerializer, ProduceSerializer,
    ProductionBatchSerializer,
)
from ..services import ProductionService
from .base import PRODUCTION_READ, SUPERVISORS


class BOMViewSet(viewsets.ModelViewSet):
    queryset = BillOfMaterials.objects.select_related(
        'finished_product'
    ).prefetch_related('items__raw_material', 'cost_components').all()
    serializer_class = BOMSerializer
    filterset_fields = ['finished_product']
    search_fields = ['finished_product__name', 'description']
    permission_entity = 'manufacturing.boms'
    role_access = {'read': PRODUCTION_READ, 'write': ['warehouse', 'supervisor']}
    # Bulk production without scans needs supervisor permission (it is flagged in the mismatch log)
    action_role_access = {'produce': SUPERVISORS}

    @staticmethod
    def _finished_product(product_id):
        product = Product.objects.get(id=product_id)
        if product.type not in ('finished', 'semi'):
            raise ValueError(f"{product.sku} is a {product.type} material — a BOM makes a finished or semi-finished product.")
        if not product.is_active:
            raise ValueError(f"{product.sku} is inactive.")
        return product

    @staticmethod
    def _write_items(bom, items):
        seen = set()
        for item in items:
            material = Product.objects.get(id=item['raw_material_id'])
            if material.id == bom.finished_product_id:
                raise ValueError('A product cannot be a material of itself.')
            if material.id in seen:
                raise ValueError(f"{material.sku} is listed twice — put the total quantity on one line.")
            if material.type not in ('raw', 'semi'):
                raise ValueError(f"{material.sku} is a finished product — materials must be raw or semi-finished.")
            if not material.is_active:
                raise ValueError(f"{material.sku} is inactive.")
            seen.add(material.id)
            bom.items.create(raw_material=material, quantity_needed=item['quantity_needed'])

    @transaction.atomic
    def create(self, request, *args, **kwargs):
        serializer = BOMCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        product = self._finished_product(data['finished_product'])
        bom = BillOfMaterials.objects.create(finished_product=product, description=data['description'])
        self._write_items(bom, data['items'])
        for comp in data['cost_components']:
            bom.cost_components.create(**comp)
        return Response(BOMSerializer(bom).data, status=status.HTTP_201_CREATED)

    @transaction.atomic
    def update(self, request, *args, **kwargs):
        """Sending `items` or `cost_components` replaces that list."""
        bom = self.get_object()
        serializer = BOMUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if 'description' in data:
            bom.description = data['description']
            bom.save(update_fields=['description', 'updated_at'])
        if 'items' in data:
            bom.items.all().delete()
            self._write_items(bom, data['items'])
        if 'cost_components' in data:
            bom.cost_components.all().delete()
            for comp in data['cost_components']:
                bom.cost_components.create(**comp)
        return Response(BOMSerializer(self.get_queryset().get(id=bom.id)).data)

    def destroy(self, request, *args, **kwargs):
        bom = self.get_object()
        if bom.batches.exists() or bom.runs.exists():
            return Response(
                {'error': 'This BOM has production history (batches / runs), so it cannot be deleted. '
                          'Edit it instead — past batches keep their own recorded costs.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        bom.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['post'], url_path='add-cost-component')
    def add_cost_component(self, request, pk=None):
        """Add a cost line (raw_material, coating, labor, electricity, packaging, machine, overhead)."""
        bom = self.get_object()
        serializer = CostComponentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        comp = ProductionCostComponent.objects.create(bom=bom, **serializer.validated_data)
        return Response(CostComponentSerializer(comp).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['delete'], url_path=r'cost-components/(?P<component_id>[^/.]+)')
    def remove_cost_component(self, request, pk=None, component_id=None):
        bom = self.get_object()
        bom.cost_components.filter(id=component_id).delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['get'], url_path='check-availability')
    def check_availability(self, request, pk=None):
        """Can we make ?quantity=N in ?warehouse_id=...? Shows shortages and the maximum possible."""
        bom = self.get_object()
        quantity = Decimal(request.query_params.get('quantity', '1'))
        warehouse_id = request.query_params.get('warehouse_id')
        if not warehouse_id:
            return Response({'error': 'warehouse_id is required'}, status=400)
        rows, max_possible = [], None
        for item in bom.items.all():
            available = InventoryService.get_stock(item.raw_material_id, warehouse_id)
            needed = item.quantity_needed * quantity
            possible = int(available // item.quantity_needed) if item.quantity_needed > 0 else 0
            max_possible = possible if max_possible is None else min(max_possible, possible)
            rows.append({
                'raw_material': item.raw_material.name, 'sku': item.raw_material.sku,
                'needed': needed, 'available': available, 'short': max(needed - available, 0),
            })
        return Response({
            'quantity': quantity,
            'can_produce': all(r['short'] == 0 for r in rows),
            'max_possible': max_possible or 0,
            'materials': rows,
        })

    @action(detail=True, methods=['get'], url_path='warehouses')
    def warehouses(self, request, pk=None):
        """How many units each warehouse can make from the materials it holds (most first)."""
        bom = self.get_object()
        items = list(bom.items.all())
        stock = {}
        for inv in Inventory.objects.filter(product_id__in=[i.raw_material_id for i in items]):
            stock[(inv.warehouse_id, inv.product_id)] = inv.quantity
        rows = []
        for wh in Warehouse.objects.filter(is_active=True).order_by('name'):
            possible = [
                int(stock.get((wh.id, i.raw_material_id), 0) // i.quantity_needed)
                for i in items if i.quantity_needed > 0
            ]
            rows.append({'id': wh.id, 'name': wh.name, 'code': wh.code,
                         'max_possible': max(min(possible), 0) if possible else None})
        rows.sort(key=lambda r: -(r['max_possible'] or 0))
        return Response(rows)

    @action(detail=False, methods=['post'], url_path='produce')
    def produce(self, request):
        """Bulk production entry without machine scans (supervisor only, flagged)."""
        serializer = ProduceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            result = ProductionService.produce(user=request.user, **serializer.validated_data)
        except ValueError as e:
            return Response({'success': False, 'error': str(e)}, status=400)
        return Response({
            'success': True,
            'data': {
                'batch': ProductionBatchSerializer(result['batch']).data,
                'produced': result['produced'],
                'cost_per_unit': result['cost_per_unit'],
                'total_cost': result['total_cost'],
            }
        })
