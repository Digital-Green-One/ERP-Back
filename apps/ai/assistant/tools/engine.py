"""
The engine of the assistant's tools: how a tool is declared, which tools a user is offered, and how one is run.

The tools themselves are tables in the area modules next to this file (inventory.py, sales.py, due_collection.py,
purchasing.py, money.py, accounting.py, people.py, payroll.py, reports.py); `tools/__init__.py` joins them. Every tool is
one call of the ERP's own REST API (gateway.py), so a tool can never do more than the user may do in the app: the API
checks the permission, the company and the module switch on every call.

Which tools the model is OFFERED is worked out from the real routes, not from a second list that could drift:

    module  = the module of the view behind the tool's path       (apps.core.system.middleware.modules_for_view)
    perm    = the permission code that route needs for that method (apps.core.system.access.required_permission)

A tool is offered when its module is on for the company and the user holds its permission (admins hold all). A seller
is therefore never told about payroll tools, and a company with manufacturing switched off never hears of machines.
The API still decides: an offered tool can come back "not allowed" and the model explains it.

To add a tool: one row in the table of its area (a new area: a new module, listed in tools/__init__.py), and one call in
the "every read tool" test, which fails if a tool is missing there.
"""
import json
import re
import uuid
from dataclasses import dataclass
from functools import lru_cache
from types import SimpleNamespace
from typing import Any, Callable

from django.urls import Resolver404, resolve

from apps.core.accounts.access import has_perm
from apps.core.system import access as system_access
from apps.core.system.middleware import modules_for_view

from ..context import SessionContext
from ..gateway import API_ROOT, GatewayError

MAX_REMOTE_ARGS_CHARS = 20_000      # what the model may send to a connected server in one call
MAX_ROWS = 25                       # rows of a list shown to the model; the rest is "has_more"
METHODS = 'cash | bank_transfer | cheque | mobile_banking | card'
_PLACEHOLDER = uuid.UUID(int=1)


@dataclass(frozen=True)
class Param:
    name: str                       # what the model calls it
    description: str = ''
    type: str = 'string'            # string | integer | boolean | uuid | array
    required: bool = False
    api: str = ''                   # the API's own name (query string key or body key) when it differs
    enum: tuple[str, ...] = ()
    schema: dict | None = None      # full JSON schema, for arrays of objects

    @property
    def key(self) -> str:
        return self.api or self.name


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    path: str                       # '/customers/{customer_id}/statement/' (relative to /api/v1)
    params: tuple[Param, ...] = ()
    method: str = 'GET'
    paged: bool = False             # adds the `page` argument
    fixed: tuple[tuple[str, str], ...] = ()   # query parameters that are always sent
    run: Callable | None = None     # custom (gateway, args, ctx) -> data, when a plain call is not enough
    # custom (user, ctx, module_states) -> bool, when "its route's module is on and its permission is held" is not the
    # rule (the report tool: offered when the user may open at least one report)
    available: Callable | None = None
    # a tool of a connected MCP server (tools/remote.py): its own JSON schema is used as it is, its arguments pass through
    # as sent (the server checks them), and `remote` is the connector's name, so its results are marked as outside data
    raw_schema: dict | None = None
    remote: str = ''

    @property
    def write(self) -> bool:
        """Needs the user's approval before it runs. (A remote tool the administrator did not mark read-only counts as
        one: it is declared with method POST.)"""
        return self.method != 'GET'

    def requirements(self) -> tuple[tuple[str, ...], str | None]:
        """(modules, permission code) read from the route this tool's path resolves to."""
        return route_requirements(self.path, self.method) if self.path else ((), None)

    def is_offered(self, user, ctx: SessionContext, module_states: dict[str, bool]) -> bool:
        if self.write and not ctx.allow_changes:
            return False
        if self.available is not None:
            return bool(self.available(user, ctx, module_states))
        modules, perm = self.requirements()
        return all(module_states.get(m, True) for m in modules) and (perm is None or has_perm(user, perm))

    def all_params(self) -> tuple[Param, ...]:
        return self.params + ((Param('page', 'Page number, from 1', type='integer'),) if self.paged else ())

    def input_schema(self) -> dict:
        """The JSON schema the model sees for this tool's arguments."""
        if self.raw_schema is not None:
            return self.raw_schema
        properties, required = {}, []
        for p in self.all_params():
            if p.schema:
                prop = dict(p.schema)
            else:
                prop = {'type': 'string' if p.type == 'uuid' else p.type}
                if p.enum:
                    prop['enum'] = list(p.enum)
            if p.description:
                prop['description'] = p.description
            properties[p.name] = prop
            if p.required:
                required.append(p.name)
        return {'type': 'object', 'properties': properties, **({'required': required} if required else {})}

    def definition(self) -> dict:
        """The tool as the model API takes it."""
        return {'name': self.name, 'description': self.description, 'input_schema': self.input_schema()}


def P(name, description='', **kw) -> Param:
    return Param(name, description, **kw)


def ID(name, description, **kw) -> Param:
    return Param(name, description, type='uuid', **kw)


QUERY = P('query', 'Words to search for', api='search')
DATE_FROM = P('date_from', 'From date, YYYY-MM-DD')
DATE_TO = P('date_to', 'To date, YYYY-MM-DD')


# ───────────────────────────── what each tool needs (from the real routes) ─────────────────────────────

@lru_cache(maxsize=None)
def route_requirements(path: str, method: str) -> tuple[tuple[str, ...], str | None]:
    """(modules, permission code) of the route a tool path resolves to."""
    url = re.sub(r'\{\w+\}', str(_PLACEHOLDER), path)
    try:
        match = resolve(f"{API_ROOT}{url}")
    except Resolver404 as exc:                      # a tool pointing at nothing is a bug, and a test catches it
        raise LookupError(f"No route for tool path {path}") from exc
    view = getattr(match.func, 'cls', None) or getattr(match.func, 'view_class', None)
    actions = getattr(match.func, 'actions', None)
    shim = SimpleNamespace(
        permission_entity=getattr(view, 'permission_entity', None),
        action=(actions or {}).get(method.lower()) if actions else None,
        action_map=actions,
        permission_actions=getattr(view, 'permission_actions', {}),
        action_role_access=getattr(view, 'action_role_access', {}),
    )
    return modules_for_view(f"{view.__module__}.{view.__qualname__}"), system_access.required_permission(shim, method)


def offered(tools, user, ctx: SessionContext, module_states: dict[str, bool]) -> list[Tool]:
    """The tools to show the model for this user, in this company (same order as `tools`)."""
    return [t for t in tools if t.is_offered(user, ctx, module_states)]


# ───────────────────────────────────────── running ─────────────────────────────────────────

def _clean(tool: Tool, args: dict) -> dict:
    """Checks the model's arguments against the declaration (ids are ids: nothing else can reach a URL)."""
    if not isinstance(args, dict):
        raise ValueError('Arguments must be an object.')
    if tool.raw_schema is not None:                 # a remote tool: its server defines and checks the arguments
        if len(json.dumps(args, default=str)) > MAX_REMOTE_ARGS_CHARS:
            raise ValueError('The arguments are too large.')
        return args
    clean = {}
    for p in tool.all_params():
        value = args.get(p.name)
        if value in (None, ''):
            if p.required:
                raise ValueError(f"'{p.name}' is required.")
            continue
        if p.type == 'uuid':
            try:
                value = str(uuid.UUID(str(value)))
            except ValueError:
                raise ValueError(f"'{p.name}' must be an id from a search tool, got {value!r}.") from None
        elif p.type == 'integer':
            try:
                value = int(value)
            except (TypeError, ValueError):
                raise ValueError(f"'{p.name}' must be a whole number.") from None
        elif p.type == 'boolean' or p.name == 'today':
            value = 'true' if value in (True, 'true', 'True', 1, '1') else ''
        elif p.type == 'array':
            if not isinstance(value, list) or not value:
                raise ValueError(f"'{p.name}' must be a non-empty list.")
            for line in value:
                if not isinstance(line, dict):
                    raise ValueError(f"Each of '{p.name}' must be an object.")
                if 'product_id' in line:
                    try:
                        line['product_id'] = str(uuid.UUID(str(line['product_id'])))
                    except ValueError:
                        raise ValueError(f"product_id must be an id from search_products, got {line['product_id']!r}.") from None
        else:
            value = str(value)
        if p.enum and value not in p.enum:
            raise ValueError(f"'{p.name}' must be one of: {', '.join(p.enum)}.")
        clean[p.name] = value
    return clean


def trim(data: Any) -> Any:
    """Lists (paged or bare) are cut so one call cannot flood the model's context."""
    if isinstance(data, list):
        return {'total_count': len(data), 'showing': min(len(data), MAX_ROWS), 'has_more': len(data) > MAX_ROWS,
                'results': data[:MAX_ROWS]}
    if isinstance(data, dict) and isinstance(data.get('results'), list):
        rows = data['results'][:MAX_ROWS]
        return {'total_count': data.get('count', len(rows)), 'showing': len(rows),
                'has_more': bool(data.get('next')) or len(data['results']) > MAX_ROWS, 'results': rows}
    return data


def _prepare(tool: Tool, clean: dict) -> tuple[str, dict]:
    """(path, payload) of a plain tool call: ids go into the path, the rest into the query string or the body."""
    path = tool.path.format(**{k: v for k, v in clean.items() if '{' + k + '}' in tool.path})
    by_key = {p.name: p.key for p in tool.all_params()}
    payload = {by_key[k]: v for k, v in clean.items() if '{' + k + '}' not in tool.path}
    return path, payload


def execute(tool: Tool, args: dict, gateway, ctx: SessionContext) -> tuple[str, bool]:
    """Runs a tool. Returns (text for the model, is_error). Failures are text the model can explain, never exceptions."""
    try:
        clean = _clean(tool, args)
        if tool.run:
            data = tool.run(gateway, clean, ctx)
        else:
            path, payload = _prepare(tool, clean)
            if tool.method == 'GET':
                data = gateway.get(path, {**dict(tool.fixed), **payload})
            else:
                data = gateway.post(path, payload)
        return json.dumps(trim(data), default=str, ensure_ascii=False), False
    except (ValueError, GatewayError) as exc:
        return json.dumps({'error': str(exc)}, ensure_ascii=False), True


def rows_of(data: Any) -> list | None:
    """The list of records in a tool's answer (a bare list, or the `results` / `rows` / `customers` of a wrapper)."""
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ('results', 'rows', 'customers'):
            if isinstance(data.get(key), list):
                return data[key]
    return None


def fetch_rows(tool: Tool, clean: dict, gateway, ctx: SessionContext, cap: int) -> tuple[list, bool]:
    """ALL the records of a list tool (up to `cap`), page by page, through the API as the user: so only what the user may
    see, in their company. Returns (rows, more_exist). Used to load data into the analysis sandbox."""
    if tool.run:
        rows = rows_of(tool.run(gateway, clean, ctx))
        if rows is None:
            raise ValueError(f"{tool.name} does not return a list of records.")
        return rows[:cap], len(rows) > cap
    path, payload = _prepare(tool, clean)
    params = {**dict(tool.fixed), **payload}
    rows, page, more = [], 1, False
    while True:
        data = gateway.get(path, {**params, **({'page': page, 'page_size': 100} if tool.paged else {})})
        chunk = rows_of(data)
        if chunk is None:
            raise ValueError(f"{tool.name} returns one record, not a list: use a list tool as the source.")
        rows.extend(chunk)
        more = bool(isinstance(data, dict) and data.get('next'))
        if not tool.paged or not more or len(rows) >= cap:
            break
        page += 1
    return rows[:cap], more or len(rows) > cap
