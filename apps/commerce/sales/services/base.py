from decimal import Decimal

from django.db.models import Q


WALK_IN_CODE = 'WALK-IN'


ZERO = Decimal('0')

# an order a customer still owes money on
OPEN_ORDER = Q(balance__gt=0) & ~Q(status__in=['draft', 'cancelled'])
