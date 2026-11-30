"""
Automatic change log: for the major models below, every create / update / delete is written to
audit.ChangeLog with the fields that changed (old → new) and the user who did it.

During an API request the changes are collected and written once at the end, merged per record
(an order that is created and then re-totalled shows as one "created" entry), and only if the
request succeeded — a request that failed was rolled back, so nothing really changed.
Outside a request (management commands, shell) entries are written straight away.
"""
from contextvars import ContextVar
from datetime import date, datetime, time
from decimal import Decimal
from uuid import UUID

from django.db.models import Model
from django.db.models.expressions import Combinable
from django.db.models.signals import post_delete, post_save, pre_save

# model label → how to name one record in the log
TRACKED = {
    'products.Product': lambda o: f"{o.sku} - {o.name}",
    'products.Category': lambda o: o.name,
    'warehouse.Warehouse': lambda o: f"{o.code} - {o.name}",
    'warehouse.StockTransfer': lambda o: str(o),
    'warehouse.StockAdjustment': lambda o: str(o),
    'sales.Customer': lambda o: f"{o.customer_code} - {o.name}",
    'sales.SalesOrder': lambda o: o.order_number,
    'sales.SalesReturn': lambda o: o.return_number,
    'purchases.Supplier': lambda o: f"{o.supplier_code} - {o.company_name}",
    'purchases.PurchaseOrder': lambda o: o.po_number,
    'purchases.PurchaseReturn': lambda o: o.return_number,
    'finance.Payment': lambda o: o.payment_number,
    'finance.MoneyAccount': lambda o: f"{o.code} - {o.name}",
    'treasury.MoneyTransfer': lambda o: o.transfer_number,
    'expenses.ExpenseCategory': lambda o: o.name,
    'expenses.Expense': lambda o: o.expense_number,
    'accounting.Account': lambda o: f"{o.code} {o.name}",
    'accounting.AccountMapping': lambda o: o.key,
    'hr.Employee': lambda o: f"{o.employee_code} {o.full_name}",
    'hr.Department': lambda o: o.name,
    'hr.Shift': lambda o: o.name,
    'hr.LeaveType': lambda o: o.name,
    'hr.LeaveRequest': lambda o: f"{o.employee.employee_code} {o.start_date}–{o.end_date}",
    'hr.Attendance': lambda o: f"{o.employee.employee_code} {o.date}",
    'payroll.SalaryComponent': lambda o: o.code,
    'payroll.SalaryStructure': lambda o: f"{o.employee.employee_code} from {o.effective_from}",
    'payroll.PieceRate': lambda o: o.product.sku,
    'payroll.SalaryAdvance': lambda o: o.advance_number,
    'payroll.PayrollRun': lambda o: o.run_number,
    'manufacturing.BillOfMaterials': lambda o: str(o),
    'manufacturing.Machine': lambda o: f"{o.code} - {o.name}",
    'collection.DailyCollection': lambda o: o.collection_number,
    'collection.DailyClosing': lambda o: f"Closing {o.date}",
    'accounts.User': lambda o: o.email,
    'accounts.Role': lambda o: o.name,
    'accounts.AccessGroup': lambda o: o.name,
    'tenancy.Organization': lambda o: o.name,
    'tenancy.Membership': lambda o: f"{o.user.email} in {o.organization.name}",
    'system.ModuleState': lambda o: o.key,
    'system.FeatureState': lambda o: o.key,
}
IGNORED_FIELDS = {'created_at', 'updated_at', 'password', 'last_login'}

# per-request buffer: {(label, pk): entry}; None = not inside a request
_buffer: ContextVar = ContextVar('changelog_buffer', default=None)
_request: ContextVar = ContextVar('changelog_request', default=None)


def plain(value):
    """JSON-safe value for the log."""
    if isinstance(value, Decimal):
        return format(value.normalize(), 'f')   # 30.00 → "30", 2.5000 → "2.5"
    if isinstance(value, (UUID, date, datetime, time)):
        return value.isoformat() if not isinstance(value, UUID) else str(value)
    if isinstance(value, Model):
        return str(value.pk)
    return value


def field_names(model):
    return [f.attname for f in model._meta.concrete_fields if f.name not in IGNORED_FIELDS
            and f.attname not in IGNORED_FIELDS and not f.primary_key]


def snapshot(instance, names):
    values = {}
    for name in names:
        value = getattr(instance, name, None)
        if isinstance(value, Combinable):   # e.g. quantity = F('quantity') + 1: real value unknown here
            continue
        values[name] = plain(value)
    return values


def _label(instance):
    try:
        return str(TRACKED[instance._meta.label](instance))[:300]
    except Exception:
        return str(instance.pk)


def _pre_save(sender, instance, update_fields=None, **kwargs):
    if instance._state.adding or instance.pk is None:
        instance._changelog_old = None
        return
    names = [n for n in field_names(sender) if not update_fields or n in update_fields
             or n.removesuffix('_id') in update_fields]
    old = sender._default_manager.filter(pk=instance.pk).values(*names).first()
    instance._changelog_old = {k: plain(v) for k, v in old.items()} if old else None


def _post_save(sender, instance, created, update_fields=None, **kwargs):
    old = getattr(instance, '_changelog_old', None)
    names = list(old) if old else field_names(sender)
    new = snapshot(instance, names)
    if created or old is None:
        _record(instance, 'created', {}, new)
    else:
        _record(instance, 'updated', old, new)


def _post_delete(sender, instance, **kwargs):
    _record(instance, 'deleted', snapshot(instance, field_names(sender)), {})


def _record(instance, action, old, new):
    key = (instance._meta.label, str(instance.pk))
    buffer = _buffer.get()
    if buffer is None:
        _write(key, {'action': action, 'old': old, 'new': new, 'label': _label(instance)}, user=None, path='')
        return
    entry = buffer.get(key)
    if entry is None:
        buffer[key] = {'action': action, 'old': dict(old), 'new': dict(new), 'label': _label(instance)}
        return
    entry['label'] = _label(instance) if action != 'deleted' else entry['label']
    if action == 'deleted':
        if entry['action'] == 'created':   # made and removed in the same request: nothing to keep
            del buffer[key]
            return
        entry['action'] = 'deleted'
        for k, v in old.items():
            entry['old'].setdefault(k, v)
        entry['new'] = {}
        return
    for k, v in old.items():
        entry['old'].setdefault(k, v)       # keep the value from before the request
    entry['new'].update(new)


def _changes(entry):
    action, old, new = entry['action'], entry['old'], entry['new']
    if action == 'created':
        return {k: [None, v] for k, v in new.items() if v not in (None, '', [], {})}
    if action == 'deleted':
        return {k: [v, None] for k, v in old.items() if v not in (None, '', [], {})}
    return {k: [old.get(k), v] for k, v in new.items() if k in old and old.get(k) != v}


def _write(key, entry, user, path):
    from .models import ChangeLog

    changes = _changes(entry)
    if entry['action'] == 'updated' and not changes:
        return
    ChangeLog.objects.create(
        entity_type=key[0], entity_id=key[1], entity_label=entry['label'], action=entry['action'],
        changes=changes, user=user if getattr(user, 'is_authenticated', False) else None, path=path[:300],
    )


def start_request(request):
    """Begin collecting changes for this request (called by the audit middleware)."""
    return _buffer.set({}), _request.set(request)


def finish_request(tokens, request, succeeded):
    """Write the collected changes (only if the request succeeded) and stop collecting."""
    buffer = _buffer.get()
    _buffer.reset(tokens[0])
    _request.reset(tokens[1])
    if not succeeded or not buffer:
        return
    user = getattr(request, 'user', None)
    for key, entry in buffer.items():
        _write(key, entry, user, request.path)


def connect():
    from django.apps import apps

    for label in TRACKED:
        model = apps.get_model(label)
        pre_save.connect(_pre_save, sender=model, dispatch_uid=f'changelog-pre-{label}')
        post_save.connect(_post_save, sender=model, dispatch_uid=f'changelog-post-{label}')
        post_delete.connect(_post_delete, sender=model, dispatch_uid=f'changelog-del-{label}')
