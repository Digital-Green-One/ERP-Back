from django.urls import resolve, Resolver404

from . import changelog
from .request_log import log_action, parse_json_body

WRITE_METHODS = {'POST', 'PUT', 'PATCH', 'DELETE'}
METHOD_ACTIONS = {'POST': 'create', 'PUT': 'update', 'PATCH': 'update', 'DELETE': 'delete'}
# Auth endpoints write their own (richer) log entries
SKIP_PATHS = ('/api/v1/auth/login/', '/api/v1/auth/refresh/', '/api/v1/auth/logout/')
MAX_BODY = 64 * 1024
ACTION_NAMES = {'partial_update': 'update', 'destroy': 'delete'}


class AuditLogMiddleware:
    """Writes one AuditLog row for every write request to the API (employees, customers and vendors)."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        should_log = (
            request.method in WRITE_METHODS
            and request.path.startswith('/api/')
            and not request.path.startswith(SKIP_PATHS)
        )
        body = None
        if should_log and int(request.META.get('CONTENT_LENGTH') or 0) <= MAX_BODY:
            # Read the body now; DRF consumes the stream later
            body = parse_json_body(request.body, request.content_type)

        # collect field changes made while handling this request (written once, if it succeeded)
        tokens = changelog.start_request(request) if request.method in WRITE_METHODS else None
        try:
            response = self.get_response(request)
        except Exception:
            if tokens:
                changelog.finish_request(tokens, request, succeeded=False)
            raise
        if tokens:
            try:
                changelog.finish_request(tokens, request, succeeded=response.status_code < 400)
            except Exception:  # never break a request because logging failed
                pass

        if should_log:
            try:
                self._write(request, response, body)
            except Exception:  # never break a request because logging failed
                pass
        return response

    def _write(self, request, response, body):
        try:
            match = resolve(request.path)
        except Resolver404:
            return

        view_cls = getattr(match.func, 'cls', None)
        view_actions = getattr(match.func, 'actions', None) or {}
        action = view_actions.get(request.method.lower()) or METHOD_ACTIONS[request.method]
        action = ACTION_NAMES.get(action, action).replace('_', '-')

        entity_type = match.view_name
        queryset = getattr(view_cls, 'queryset', None)
        if queryset is not None:
            entity_type = queryset.model._meta.label
        elif view_cls is not None:
            entity_type = view_cls.__name__

        entity_id = match.kwargs.get('pk', '')
        data = getattr(response, 'data', None)
        if not entity_id and isinstance(data, dict):
            entity_id = data.get('id', '')

        log_action(
            user=request.user,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            new_values=body,
            request=request,
            status_code=response.status_code,
            response_data=data,
        )
