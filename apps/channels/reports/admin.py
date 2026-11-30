"""
Reports inside Django admin (/admin/reports/).

Each page reuses the matching REST report view and shows its JSON as plain admin tables,
so the numbers are always the same as the API.
"""
from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.template.response import TemplateResponse
from django.urls import path
from django.utils.html import escape
from django.utils.module_loading import import_string
from django.utils.safestring import mark_safe
from rest_framework.request import Request

from apps.core.system import registry
from apps.core.system.services import ModuleService, can_open_report


def _check_access(request):
    """Anyone who may open at least one report."""
    if not _reports(request):
        raise PermissionDenied


def _reports(request):
    """Registered reports (see each app's manifest.py) this user may open, while their module is on."""
    states = ModuleService.enabled_map()
    if not states['reports']:
        return {}
    return {
        slug: report for slug, report in registry.reports().items()
        if states[report.module] and can_open_report(request.user, report)
    }


def to_html(data):
    """Render report JSON: dict → key/value table, list of dicts → table, nested → sections."""
    if isinstance(data, dict):
        scalars = {k: v for k, v in data.items() if not isinstance(v, (dict, list))}
        nested = {k: v for k, v in data.items() if isinstance(v, (dict, list))}
        html = ''
        if scalars:
            rows = ''.join(f'<tr><th>{escape(k)}</th><td>{escape(v)}</td></tr>' for k, v in scalars.items())
            html += f'<table>{rows}</table>'
        for key, value in nested.items():
            html += f'<h2 style="margin-top:20px">{escape(key.replace("_", " ").title())}</h2>{to_html(value)}'
        return html
    if isinstance(data, list):
        if not data:
            return '<p>No rows.</p>'
        if not isinstance(data[0], dict):
            return escape(', '.join(map(str, data)))
        cols = list(dict.fromkeys(k for row in data for k in row))
        head = ''.join(f'<th>{escape(c)}</th>' for c in cols)
        body = ''.join(
            '<tr>' + ''.join(
                f'<td>{to_html(row.get(c)) if isinstance(row.get(c), (dict, list)) else escape(row.get(c, ""))}</td>'
                for c in cols
            ) + '</tr>'
            for row in data
        )
        return f'<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
    return escape(data)


def report_index(request):
    _check_access(request)
    context = {**admin.site.each_context(request), 'title': 'Reports',
               'reports': [(slug, r.title) for slug, r in _reports(request).items()]}
    return TemplateResponse(request, 'admin/erp_report.html', context)


def report_view(request, slug):
    _check_access(request)
    reports = _reports(request)
    if slug not in reports:
        raise PermissionDenied
    report = reports[slug]
    title, view_class, fields, group_by = report.title, import_string(report.view), report.filters, report.group_by

    drf_request = Request(request)
    drf_request.user = request.user
    view = view_class()
    view.request, view.format_kwarg = drf_request, None
    error, table = None, ''
    try:
        table = mark_safe(to_html(view.get(drf_request).data))
    except (ValueError, TypeError) as exc:
        error = str(exc)

    context = {
        **admin.site.each_context(request),
        'title': title,
        'slug': slug,
        'fields': [(f, request.GET.get(f, '')) for f in fields],
        'group_by': group_by,
        'current_group_by': request.GET.get('group_by', group_by[0] if group_by else ''),
        'table': table,
        'error': error,
        'reports': [(s, r.title) for s, r in reports.items()],
    }
    return TemplateResponse(request, 'admin/erp_report.html', context)


_default_get_urls = admin.site.get_urls


def get_urls():
    return [
        path('reports/', admin.site.admin_view(report_index), name='erp-reports'),
        path('reports/<slug:slug>/', admin.site.admin_view(report_view), name='erp-report'),
    ] + _default_get_urls()


admin.site.get_urls = get_urls
admin.site.index_template = 'admin/erp_index.html'
admin.site.site_header = 'ERP Administration'
admin.site.site_title = 'ERP Admin'
admin.site.index_title = 'SCM · Sales · HR · Finance'
