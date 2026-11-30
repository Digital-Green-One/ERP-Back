"""
Who may do what: user → role → access groups → permission codes.

- user_type 'admin' (and Django superusers) may do everything.
- user_type 'general': the codes of every group of their role, plus the groups marked for_everyone.
- customers and vendors have no staff permissions (they use the portal).

What codes exist is apps/core/system/access.py. The default groups below are built from the role
rules the views carried before groups existed (`role_access` / `action_role_access`), so switching
to groups changed nobody's access. Those attributes are now only the defaults for seed_access.
"""
from django.db import transaction
from django.db.models import Q

from apps.core.system import access as system_access
from apps.core.system import registry

EVERYONE = 'Everyone'
FULL_ACCESS = 'Full access'
ANY = '*'
SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


def is_admin(user):
    return bool(user and user.is_authenticated
                and (user.is_superuser or getattr(user, 'user_type', None) == 'admin'))


def is_staff_user(user):
    return bool(user and user.is_authenticated and getattr(user, 'user_type', None) in ('admin', 'general'))


def permission_codes(user):
    """The codes this user holds (read once per request). Admins: every code."""
    cached = getattr(user, '_access_codes', None)
    if cached is not None:
        return cached
    from .models import AccessGroup

    if not is_staff_user(user):
        codes = frozenset()
    elif is_admin(user):
        codes = frozenset(system_access.catalog())
    else:
        rows = AccessGroup.objects.filter(Q(for_everyone=True) | Q(roles__id=user.role_id)).distinct()
        codes = frozenset(code for group in rows.values_list('permissions', flat=True) for code in group)
    user._access_codes = codes
    return codes


def has_perm(user, code):
    return is_admin(user) or code in permission_codes(user)


# ───────────────────────── default groups ─────────────────────────

def _old_rule(view, method, action):
    """The roles the view allowed for this call before groups existed ('*' = any staff)."""
    per_action = getattr(view, 'action_role_access', {})
    if action in per_action:
        return set(per_action[action])
    access = getattr(view, 'role_access', None)
    if not access:
        return {ANY}
    allowed = set(access.get('write', ()))
    if method in SAFE_METHODS:
        allowed |= set(access.get('read', ()))
    return allowed


def default_grants():
    """{role name or '*': set of codes} from the old role rules and each Entity's `defaults`."""
    grants = {}
    for code, item in system_access.catalog().items():
        for view, method, action in item['routes']:
            for role in _old_rule(view, method, action):
                grants.setdefault(role, set()).add(code)
    for entity in registry.entities().values():
        for role, actions in entity.defaults.items():
            grants.setdefault(role, set()).update(f"{entity.key}.{a}" for a in actions)
    return grants


@transaction.atomic
def seed_defaults(AccessGroup, Role, reset=False):
    """
    Create the default groups and give them to the roles:
      'Everyone'               what any staff member could use (marked for_everyone)
      '<Role> (default)'       what that role could do, given to that role
      'Full access'            every code, given to 'manager' (managers could do everything)
      '<Module>: view' / 'full'  building blocks, one pair per module, for new roles
    Existing groups are left as they are unless reset=True (then default groups get the defaults again).
    Model classes are passed in so a migration can call this with its historical models.
    Returns the names of the groups created or reset.
    """
    every_code = set(system_access.catalog())
    grants = default_grants()
    touched = []

    def put(name, codes, module='', for_everyone=False, description=''):
        group = AccessGroup.objects.filter(name=name).first()
        if group and not (reset and group.is_default):
            return group
        if group is None:
            group = AccessGroup(name=name, is_default=True)
        group.permissions = sorted(codes & every_code)
        group.module, group.for_everyone, group.description = module, for_everyone, description
        group.save()
        touched.append(name)
        return group

    put(EVERYONE, grants.pop(ANY, set()), for_everyone=True,
        description='Every general user has these: shared lists like products and warehouses.')
    for role_name, codes in sorted(grants.items()):
        role, _ = Role.objects.get_or_create(name=role_name)
        title = role_name.upper() if len(role_name) <= 2 else role_name.title()   # HR, not Hr
        group = put(f"{title} (default)", codes,
                    description=f"What the {role_name} role could do before access groups existed.")
        role.groups.add(group)
    manager, _ = Role.objects.get_or_create(name='manager')
    manager.groups.add(put(FULL_ACCESS, every_code, description='Every permission there is.'))

    by_module = {}
    for code, item in system_access.catalog().items():
        by_module.setdefault(item['entity'].split('.', 1)[0], set()).add(code)
    for key, codes in sorted(by_module.items()):
        name = registry.get_module(key).name
        put(f"{name}: view", {c for c in codes if c.endswith('.view')}, module=key,
            description=f"Look at everything in {name}, change nothing.")
        put(f"{name}: full", codes, module=key, description=f"Everything in {name}.")
    return touched


def prune_unknown(AccessGroup):
    """Take codes that no longer exist (an API was removed or renamed) out of every group. Returns how many groups changed."""
    known = set(system_access.catalog())
    changed = 0
    for group in AccessGroup.objects.all():
        kept = [c for c in group.permissions if c in known]
        if kept != group.permissions:
            group.permissions = kept
            group.save(update_fields=['permissions', 'updated_at'])
            changed += 1
    return changed
