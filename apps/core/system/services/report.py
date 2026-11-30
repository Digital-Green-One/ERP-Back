from django.urls import reverse
from django.utils.module_loading import import_string

from common.permissions import has_perm, is_staff_user
from .. import access, registry
from .availability import is_platform_admin
from .module import ModuleService


def report_catalog(user, module_states=None):
    """The reports this user may open: owning module on, and the user's role allowed by the report's view."""
    if module_states is None:
        module_states = ModuleService.enabled_map(as_platform_admin=is_platform_admin(user))
    catalog = []
    for report in registry.reports().values():
        if not module_states[report.module] or not module_states.get('reports', True):
            continue
        if not can_open_report(user, report):
            continue
        catalog.append({
            'slug': report.slug,
            'title': report.title,
            'module': report.module,
            'section': registry.report_section(report),
            'description': report.description,
            'path': reverse(report.url_name),
            'filters': list(report.filters),
            'group_by': list(report.group_by),
        })
    return catalog


def can_open_report(user, report):
    """The same check AccessPermission makes when the report's API is called with GET."""
    if not is_staff_user(user):
        return False
    code = access.required_permission(import_string(report.view), 'GET')
    return code is None or has_perm(user, code)
