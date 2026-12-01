from django.db import transaction

from .models import DocumentSequence
from .tenancy import NoOrganization, current_organization, current_organization_id


def _highest_suffix(values):
    """Highest numeric suffix ('PO-0012' → 12) among the values, so new numbers continue from old data."""
    highest = 0
    for value in values:
        try:
            highest = max(highest, int(str(value).rsplit('-', 1)[-1]))
        except ValueError:
            continue
    return highest


def _max_existing(model, field):
    return _highest_suffix(model.objects.values_list(field, flat=True).iterator())


def sequence_key(model, field, organization_id=None):
    """One counter per organization + model + field."""
    org = organization_id or current_organization_id()
    if org is None:
        raise NoOrganization('Document numbers need an organization.')
    return f"{org}:{model._meta.label_lower}.{field}"


def _take_number(prefix, key, highest_existing, width):
    organization = current_organization()
    if organization is not None:
        prefix = organization.prefix(prefix)
    if not DocumentSequence.objects.filter(key=key).exists():
        DocumentSequence.objects.get_or_create(key=key, defaults={'last_number': highest_existing()})
    seq = DocumentSequence.objects.select_for_update().get(key=key)
    seq.last_number += 1
    seq.save(update_fields=['last_number'])
    return f"{prefix}-{seq.last_number:0{width}d}"


@transaction.atomic
def next_number(prefix, model, field, width=4):
    """
    Return the next document number, e.g. next_number('PO', PurchaseOrder, 'po_number') → 'PO-0012'.

    One counter per organization + model + field, locked with SELECT ... FOR UPDATE, so concurrent
    requests never get the same number (the old "last + 1" approach could). The organization may use
    its own prefix instead ('SO' → 'INV', set in its settings).
    """
    return _take_number(prefix, sequence_key(model, field), lambda: _max_existing(model, field), width)


@transaction.atomic
def next_named_number(prefix, name, existing, width=4):
    """
    Like next_number, for a number that is not a column of its own (a collection slip is kept in the
    `reference` of its payments). `name` is the counter's name; `existing()` returns the numbers already
    given out, so a counter that does not exist yet continues from them.
    """
    key = f"{current_organization_id()}:{name}"
    if current_organization_id() is None:
        raise NoOrganization('Document numbers need an organization.')
    return _take_number(prefix, key, lambda: _highest_suffix(existing()), width)
