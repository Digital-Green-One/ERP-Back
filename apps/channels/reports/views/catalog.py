from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.system.services import report_catalog
from common.permissions import ANY_EMPLOYEE


class ReportCatalogView(APIView):
    """
    The reports this user may open: the module each report reads from is on and the user's role
    is allowed. The frontend builds its Reports menu and filter bars from this list.
    """
    permission_entity = None   # any staff member: their own data
    role_access = {'read': [ANY_EMPLOYEE]}

    def get(self, request):
        return Response(report_catalog(request.user))
