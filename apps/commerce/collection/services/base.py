from decimal import Decimal

from django.db.models import Q


ZERO = Decimal('0')


OPEN_ORDER = Q(balance__gt=0) & ~Q(status__in=['draft', 'cancelled'])
