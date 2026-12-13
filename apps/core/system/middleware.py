from functools import lru_cache

from django.apps import apps
from django.http import JsonResponse

from . import registry
from .services import AvailabilityService, ModuleService, is_platform_admin


@lru_cache(maxsize=None)
def modules_for_view(dotted_path, entity=None):
    """The modules an API view belongs to: its own app (or the part of the app its permission `entity` names),
    plus the module a report's data comes from."""
    module_path = dotted_path.rsplit('.', 1)[0]
    keys = []
    app_config = apps.get_containing_app_config(module_path)
    if app_config is not None:
        part = registry.part_for_view(app_config.label, entity)
        if part is not None:
            keys.append(part.key)
        elif registry.get_module(app_config.label):
            keys.append(app_config.label)
    report = registry.report_for_view(dotted_path)
    if report is not None and report.module not in keys:
        keys.append(report.module)
    return tuple(keys)


def _user(request):
    """The signed-in user: from the token TenantMiddleware already checked, else the session."""
    from apps.core.organizations.middleware import REQUEST_AUTH
    auth = getattr(request, REQUEST_AUTH, None)
    return auth[0] if auth else getattr(request, 'user', None)


class ModuleGateMiddleware:
    """
    API calls to a module that is turned off get 403 {"module_disabled": true}; also
    {"module_unavailable": true} when the platform took it away from this company.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.path.startswith('/api/'):
            return None
        target = getattr(view_func, 'cls', None) or getattr(view_func, 'view_class', None) or view_func
        keys = modules_for_view(f"{target.__module__}.{target.__qualname__}", getattr(target, 'permission_entity', None))
        if not keys:
            return None
        states = ModuleService.enabled_map(as_platform_admin=is_platform_admin(_user(request)))
        off = [key for key in keys if not states[key]]
        if not off:
            return None
        module = registry.get_module(off[0])
        unavailable = not AvailabilityService.module_map()[module.key]
        return JsonResponse({
            'success': False,
            'status_code': 403,
            'error': {
                'detail': (f"{module.name} is not available for this company." if unavailable
                           else f"The {module.name} module is turned off."),
                'module_disabled': True,
                'module_unavailable': unavailable,
                'module': module.key,
            },
        }, status=403)
