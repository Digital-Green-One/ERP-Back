"""The roles and access groups a new organization starts with (also: manage.py seed_accounts / seed_access)."""
from .access import seed_defaults
from .models import AccessGroup, Role

ROLES = [
    ('sales', 'Sales access'),
    ('warehouse', 'Inventory and warehouse access'),
    ('accountant', 'Accounting and reports access'),
    ('collector', 'Field collection access only'),
    ('manager', 'Everything except user/role administration'),
    ('purchase', 'Suppliers, purchase orders, receiving and returns'),
    ('supervisor', 'Production supervisor: machines, runs, manual entry, mismatch log'),
    ('operator', 'Machine operator: start runs and scan finished products'),
    ('hr', 'HR: employees, attendance, leave (and payroll)'),
]


def install(**_):
    """The usual roles, and the default access groups given to them. Returns {role name: Role}."""
    roles = {name: Role.objects.get_or_create(name=name, defaults={'description': description})[0]
             for name, description in ROLES}
    seed_defaults(AccessGroup, Role)
    return roles
