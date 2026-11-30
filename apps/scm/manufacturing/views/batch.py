from django.db.models import Sum, Avg, Count
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.scm.products.models import Product
from ..models import ProductionBatch
from ..serializers import ProductionBatchSerializer
from .base import PRODUCTION_READ


class ProductionBatchViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = ProductionBatch.objects.select_related(
        'bom', 'finished_product', 'warehouse', 'machine', 'operator', 'supplier'
    ).all()
    serializer_class = ProductionBatchSerializer
    filterset_fields = ['finished_product', 'warehouse', 'machine', 'entry_mode', 'is_flagged', 'source_name']
    search_fields = ['batch_number', 'source_name']
    ordering_fields = ['production_date', 'cost_per_unit', 'total_cost']
    permission_entity = 'manufacturing.batches'
    role_access = {'read': PRODUCTION_READ}

    @action(detail=False, methods=['get'], url_path='cost-summary')
    def cost_summary(self, request):
        """Per product: each batch source's cost, and the weighted average cost now used for profit."""
        batches = ProductionBatch.objects.filter(quantity_produced__gt=0)
        if request.query_params.get('product'):
            batches = batches.filter(finished_product_id=request.query_params['product'])
        summary = batches.values('finished_product__name', 'finished_product__id').annotate(
            total_produced=Sum('quantity_produced'),
            total_cost=Sum('total_cost'),
            avg_cost_per_unit=Avg('cost_per_unit'),
            batches=Count('id'),
        ).order_by('finished_product__name')
        result = []
        for row in summary:
            product_id = row['finished_product__id']
            row['weighted_avg_cost'] = (
                row['total_cost'] / row['total_produced'] if row['total_produced'] else 0
            )
            row['current_average_cost'] = Product.objects.get(id=product_id).cost_price
            row['by_source'] = list(
                batches.filter(finished_product_id=product_id)
                .values('source_name')
                .annotate(quantity=Sum('quantity_produced'), cost=Sum('total_cost'))
                .order_by('source_name')
            )
            for src in row['by_source']:
                src['cost_per_unit'] = src['cost'] / src['quantity'] if src['quantity'] else 0
            result.append(row)
        return Response(result)
