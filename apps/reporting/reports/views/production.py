from django.db.models import Sum, Count, Q
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.scm.manufacturing.models import ProductionScan, ProductionBatch, ProductionMismatch
from .base import date_range


class ProductionReportView(APIView):
    """Output and cost by machine, operator, batch source and product. ?date_from=&date_to="""
    permission_entity = 'reports.production'
    role_access = {'read': ['accountant', 'supervisor', 'warehouse']}

    def get(self, request):
        date_from, date_to = date_range(request)
        scans = ProductionScan.objects.filter(created_at__date__gte=date_from, created_at__date__lte=date_to)
        batches = ProductionBatch.objects.filter(
            production_date__gte=date_from, production_date__lte=date_to, quantity_produced__gt=0,
        )
        by_source = list(
            batches.values('finished_product_id', 'finished_product__sku', 'finished_product__name', 'source_name')
            .annotate(quantity=Sum('quantity_produced'), cost=Sum('total_cost'), batches=Count('id'))
            .order_by('finished_product__sku', 'source_name')
        )
        for row in by_source:
            row['cost_per_unit'] = round(row['cost'] / row['quantity'], 4) if row['quantity'] else 0
        return Response({
            'from': date_from, 'to': date_to,
            'by_machine': list(scans.values('machine__code', 'machine__name').annotate(
                total=Sum('quantity'), scanned=Sum('quantity', filter=Q(source='scan')),
                manual=Sum('quantity', filter=Q(source='manual'))).order_by('machine__code')),
            'by_operator': list(scans.values('operator_id', 'operator__first_name', 'operator__last_name').annotate(
                total=Sum('quantity'), scanned=Sum('quantity', filter=Q(source='scan')),
                manual=Sum('quantity', filter=Q(source='manual'))).order_by('-total')),
            'by_product_and_source': by_source,
            'flagged_batches': batches.filter(is_flagged=True).count(),
            'mismatches': list(ProductionMismatch.objects.filter(
                created_at__date__gte=date_from, created_at__date__lte=date_to,
            ).values('type').annotate(count=Count('id'), quantity=Sum('difference')).order_by('type')),
        })
