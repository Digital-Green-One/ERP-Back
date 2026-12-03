"""
The assistant's only way to the rest of the ERP: the ERP's own REST API, called as the signed-in user.

The assistant belongs to the `ai` service, which may depend on `auth` only (common/boundaries.py): it never imports
sales, finance, hr … It asks their API, so everything the API enforces applies to it unchanged: the user's
permissions, the company in their token, a module switched off for that company (403), validation. Nothing is
re-implemented, and nothing can be done that the user could not do themselves in the app.

`InProcessGateway` makes those calls inside this process (no network, no second server), through the full middleware
stack with the user's own access token. When the assistant becomes a separate service, an HTTP gateway with the same
`get` / `post` replaces it and nothing else changes.
"""
import json
from typing import Any

from django.test import Client
from django.utils import timezone

API_ROOT = '/api/v1'


class GatewayError(Exception):
    """A call failed. The message is safe to show to the model, so it can explain or try something else."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class InProcessGateway:
    def __init__(self, token: str, host: str, secure: bool = False):
        self._token, self._host, self._secure = token, host, secure
        # raise_request_exception=False: a crash inside the API comes back as a 500 response, not as an exception here
        self._client = Client(raise_request_exception=False)

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        clean = {k: v for k, v in (params or {}).items() if v not in (None, '')}
        return self._call('get', path, data=clean)

    def post(self, path: str, body: dict[str, Any]) -> Any:
        return self._call('post', path, data=json.dumps(body), content_type='application/json')

    def _call(self, method: str, path: str, **kwargs: Any) -> Any:
        url = path if path.startswith('/api/') else f"{API_ROOT}{path}"
        active = timezone.get_current_timezone()
        try:
            response = getattr(self._client, method)(
                url, secure=self._secure, HTTP_AUTHORIZATION=f"Bearer {self._token}", HTTP_HOST=self._host, **kwargs)
        finally:
            # the middleware of the inner call switches the (thread-local) time zone off when it ends
            timezone.activate(active)
        return self._read(response)

    @staticmethod
    def _read(response) -> Any:
        status = response.status_code
        if status < 400:
            return response.json() if response.content else None
        try:
            body = response.json()
        except ValueError:
            body = {}
        message = _message(body)
        flags = body.get('error') if isinstance(body, dict) and isinstance(body.get('error'), dict) else body
        if status == 401:
            raise GatewayError('The ERP session expired or is invalid. The user must sign in again.', 401)
        if status == 403:
            if isinstance(flags, dict) and flags.get('module_disabled'):
                raise GatewayError('That part of the ERP is switched off for this company.', 403)
            if isinstance(flags, dict) and flags.get('organization_access') is False:
                raise GatewayError('The user no longer has access to this company.', 403)
            raise GatewayError(message or 'The current user is not allowed to do this.', 403)
        if status == 404:
            raise GatewayError('Not found: check the id (use the search tools to get a real one).', 404)
        raise GatewayError(f"The ERP refused this ({status}): {message or 'no details'}", status)


def _message(body: Any) -> str:
    """The reason in an error answer. The ERP wraps API errors as {"success": false, "error": {...}}; its middleware
    (module switched off, company closed) answers with a flat {"detail": ...}."""
    error = body.get('error', body) if isinstance(body, dict) else body
    if isinstance(error, dict) and set(error) == {'detail'}:
        error = error['detail']
    if isinstance(error, str):
        return error
    return json.dumps(error, ensure_ascii=False, default=str)[:500] if error else ''
