from rest_framework.response import Response
from rest_framework.views import APIView

from ..services import ProductionService
from .base import PRODUCTION_READ


class LiveProductionView(APIView):
    """Live production dashboard (poll every few seconds): ?warehouse_id=..."""
    permission_entity = 'manufacturing.live'
    role_access = {'read': PRODUCTION_READ}

    def get(self, request):
        return Response(ProductionService.live_dashboard(request.query_params.get('warehouse_id')))
