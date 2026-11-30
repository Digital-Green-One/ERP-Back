from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from django.conf import settings

from common.boundaries import SERVICES
from common.permissions import is_staff_user
from .. import registry
from ..models import FeatureState
from ..services import AvailabilityService, ModuleService, FeatureService, is_platform_admin, report_catalog


class ManifestView(APIView):
    """
    What this user's app should show: modules that are on, features and their settings,
    and the reports this user may open. The frontend builds its menus from this.
    Customer / vendor logins only get the module list. `available: false` = the platform took it
    away from this company (it is off, and the app doesn't offer to turn it on); platform admins still
    get it as on (if the company's own switch is on), so they keep seeing it.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        platform = is_platform_admin(request.user)
        module_states = ModuleService.enabled_map(as_platform_admin=platform)
        available = AvailabilityService.module_map()
        data = {
            'domains': [{'key': k, 'name': v} for k, v in registry.DOMAINS.items()],
            'modules': [
                {'key': m.key, 'name': m.name, 'domain': m.domain, 'service': m.service, 'enabled': module_states[m.key],
                 'available': available[m.key]}
                for m in registry.modules().values()
            ],
            # the services and where each one lives ('' = on the same host as this API): a frontend or gateway
            # routes by this, so a service moved to its own host only needs its URL set (settings.SERVICE_URLS)
            'services': [
                {'key': key, 'name': name, 'url': settings.SERVICE_URLS.get(key, ''),
                 'modules': [m.key for m in registry.modules().values() if m.service == key]}
                for key, name in SERVICES.items()
            ],
            'ai_url': settings.SERVICE_URLS.get('ai', ''),
        }
        if is_staff_user(request.user):
            states = {s.key: s for s in FeatureState.objects.all()}
            data['features'] = {
                key: {
                    'enabled': FeatureService.is_enabled(key, states, module_states, platform),
                    'config': FeatureService.config(key, states),
                }
                for key in registry.features()
            }
            data['reports'] = report_catalog(request.user, module_states)
            data['report_sections'] = [{'key': k, 'name': v} for k, v in registry.REPORT_SECTIONS.items()]
        return Response(data)
