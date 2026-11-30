from django.db.models import Q

from common.tenancy import current_organization_id


def notify_roles(roles, title, message='', category='system', entity_type='', entity_id=''):
    """Notify every active staff member of this organization in the given roles, plus its admins and managers."""
    from apps.core.accounts.models import User
    from ..models import Notification

    members = Q(memberships__organization_id=current_organization_id(), memberships__is_active=True)
    recipients = User.objects.filter(is_active=True).filter(
        members & (Q(memberships__user_type='admin')
                   | Q(memberships__user_type='general', memberships__role__name__in=['manager', *roles]))
    ).distinct()
    Notification.objects.bulk_create([
        Notification(
            recipient=user, category=category, title=title[:200], message=message,
            entity_type=entity_type, entity_id=str(entity_id or ''),
        )
        for user in recipients
    ])
