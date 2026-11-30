"""
Permissions: which code a request needs, and the list of every code there is.

A permission code is '<entity>.<action>', e.g. 'sales.orders.confirm'.

- The **entity** is declared in the module's manifest.py (`Entity('sales.orders', 'Sales orders')`)
  and named by each API view that works on it: `permission_entity = 'sales.orders'`.
  `permission_entity = None` marks a view any staff member may use (their own profile, My HR, ...).
- The **action** comes from the request itself, so nobody has to list them by hand:

      list / retrieve / GET                   → view
      create                                  → create
      update / partial_update                 → edit
      destroy                                 → delete
      any other route (@action), when it writes → its own name: confirm, cancel, receive, approve, ...
      a GET route that had its own role rule (action_role_access) → its own name too (e.g. invoice)
      POST / PUT / PATCH / DELETE on a plain APIView → edit

  A view can rename one with `permission_actions = {'<action or METHOD>': '<code action>'}`, or point it
  at another entity's full code ('sales.orders.confirm') when the route is part of that job.
- Rules that live inside a service rather than on a route (approving a discount) are
  extra actions on the entity: `Entity(..., actions={'approve': 'Approve …'})`.

Who holds which code is data (accounts: user → role → access groups → codes); this file only knows
what exists. The catalog is built from the URL routes once, the first time it is needed.
"""
from functools import lru_cache

from django.core import checks
from django.urls import URLResolver, get_resolver

from . import registry

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')
CRUD = {'list': 'view', 'retrieve': 'view', 'create': 'create',
        'update': 'edit', 'partial_update': 'edit', 'destroy': 'delete'}
LABELS = {'view': 'View', 'create': 'Create', 'edit': 'Edit', 'delete': 'Delete'}
STAFF_PERMISSION = 'common.permissions.AccessPermission'


def action_for(view, method, action=None):
    """The permission action a call needs: `action` is the viewset action, None for a plain APIView."""
    renamed = getattr(view, 'permission_actions', {})
    if action is not None:
        if action in renamed:
            return renamed[action]
        if action in CRUD:
            return CRUD[action]
        if action in getattr(view, 'action_role_access', {}):
            return action
        return 'view' if method in SAFE_METHODS else action
    if method in renamed:
        return renamed[method]
    return 'view' if method in SAFE_METHODS else 'edit'


def required_permission(view, method):
    """The code this request needs, or None when any staff member may call it."""
    entity = getattr(view, 'permission_entity', None)
    if not entity:
        return None
    action = getattr(view, 'action', None)
    if action is None and getattr(view, 'action_map', None) is not None:
        return None   # a method this viewset route does not have: let it answer 405
    return _code(entity, action_for(view, method, action))


def _code(entity, verb):
    """'confirm' → 'sales.orders.confirm'; a full code ('sales.orders.confirm') is used as it is."""
    return verb if '.' in verb else f"{entity}.{verb}"


def label_for(view_cls, action):
    labels = getattr(view_cls, 'permission_labels', {})
    return labels.get(action) or LABELS.get(action) or action.replace('_', ' ').capitalize()


def _routes():
    """(view class, method, viewset action or None) for every API route."""
    found = []

    def walk(patterns):
        for p in patterns:
            if isinstance(p, URLResolver):
                walk(p.url_patterns)
                continue
            cls = getattr(p.callback, 'cls', None) or getattr(p.callback, 'view_class', None)
            if cls is None or not cls.__module__.startswith('apps.'):
                continue
            actions = getattr(p.callback, 'actions', None)
            if actions:
                found.extend((cls, method.upper(), name) for method, name in actions.items())
            else:
                found.extend((cls, m.upper(), None) for m in ('get', 'post', 'put', 'patch', 'delete')
                             if hasattr(cls, m))

    walk(get_resolver().url_patterns)
    return found


def _uses_staff_permission(cls):
    return any(f"{c.__module__}.{c.__name__}" == STAFF_PERMISSION
               for k in getattr(cls, 'permission_classes', ()) for c in k.__mro__)


@lru_cache(maxsize=1)
def catalog():
    """
    Every permission code: {code: {'entity', 'action', 'label', 'routes': [(view, method, action), ...]}}.
    Routes are kept so the default groups can be built from the old role rules (seed_access).
    """
    codes = {}
    for cls, method, action in _routes():
        entity = getattr(cls, 'permission_entity', None)
        if not entity:
            continue
        code = _code(entity, action_for(cls, method, action))
        entity, verb = code.rsplit('.', 1)
        entry = codes.setdefault(code, {'entity': entity, 'action': verb, 'label': label_for(cls, verb), 'routes': []})
        entry['routes'].append((cls, method, action))
    for entity in registry.entities().values():
        for verb, label in entity.actions.items():
            codes.setdefault(f"{entity.key}.{verb}", {
                'entity': entity.key, 'action': verb, 'label': label, 'routes': [],
            })
    return dict(sorted(codes.items()))


def catalog_for(module_states):
    """The catalog grouped for screens: module → entity → actions, only for modules that are on."""
    modules = {}
    for code, item in catalog().items():
        entity = registry.get_entity(item['entity'])
        if not module_states.get(entity.module, True):
            continue
        module = registry.get_module(entity.module)
        m = modules.setdefault(module.key, {
            'module': module.key, 'name': module.name, 'domain': module.domain, 'entities': {},
        })
        e = m['entities'].setdefault(entity.key, {
            'entity': entity.key, 'name': entity.name, 'description': entity.description, 'permissions': [],
        })
        e['permissions'].append({'code': code, 'action': item['action'], 'label': item['label']})
    return [{**m, 'entities': list(m['entities'].values())} for m in modules.values()]


@checks.register()
def check_permission_entities(app_configs=None, **kwargs):
    """Every staff API names a declared entity (or None, on purpose): run by `manage.py check` and the tests."""
    errors = []
    for cls in {cls for cls, *_ in _routes()}:
        if not _uses_staff_permission(cls):
            continue
        where = f"{cls.__module__}.{cls.__name__}"
        if not hasattr(cls, 'permission_entity'):
            errors.append(checks.Error(
                f"{where} has no permission_entity.",
                hint="Name the entity it works on (declared in the module's manifest.py), "
                     "or set permission_entity = None if every staff member may use it.",
                id='system.E101'))
        elif cls.permission_entity and not registry.get_entity(cls.permission_entity):
            errors.append(checks.Error(
                f"{where}: entity '{cls.permission_entity}' is not declared in any manifest.py.",
                id='system.E102'))
    return errors
