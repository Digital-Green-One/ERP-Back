from django.db import transaction

from .models import DocumentSequence
from .tenancy import NoOrganization, current_organization, current_organization_id


def _max_existing(model, field):
    """Highest numeric suffix already used, so new numbers continue from old data."""
    highest = 0
    for value in model.objects.values_list(field, flat=True).iterator():
        try:
            highest = max(highest, int(str(value).rsplit('-', 1)[-1]))
        except ValueError:
            continue
    return highest


def sequence_key(model, field, organization_id=None):
    """One counter per organization + model + field."""
    org = organization_id or current_organization_id()
    if org is None:
        raise NoOrganization('Document numbers need an organization.')
    return f"{org}:{model._meta.label_lower}.{field}"


@transaction.atomic
def next_number(prefix, model, field, width=4):
    """
    Return the next document number, e.g. next_number('PO', PurchaseOrder, 'po_number') → 'PO-0012'.

    One counter per organization + model + field, locked with SELECT ... FOR UPDATE, so concurrent
    requests never get the same number (the old "last + 1" approach could). The organization may use
    its own prefix instead ('SO' → 'INV', set in its settings).
    """
    key = sequence_key(model, field)
    organization = current_organization()
    if organization is not None:
        prefix = organization.prefix(prefix)
    if not DocumentSequence.objects.filter(key=key).exists():
        DocumentSequence.objects.get_or_create(
            key=key, defaults={'last_number': _max_existing(model, field)}
        )
    seq = DocumentSequence.objects.select_for_update().get(key=key)
    seq.last_number += 1
    seq.save(update_fields=['last_number'])
    return f"{prefix}-{seq.last_number:0{width}d}"
