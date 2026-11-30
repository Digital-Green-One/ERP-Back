"""What a new organization starts with in payroll (also: manage.py seed_payroll)."""
from decimal import Decimal

from .models import SalaryComponent

# Bangladesh-style breakdown; amounts are set per employee (house rent defaults to 50% of basic)
COMPONENTS = [
    ('HOUSE', 'House rent', Decimal('50')),
    ('MEDICAL', 'Medical allowance', Decimal('0')),
    ('TRANSPORT', 'Transport allowance', Decimal('0')),
    ('FOOD', 'Food allowance', Decimal('0')),
]


def install(**_):
    """The usual salary components (skips ones that exist). Returns how many were made."""
    return sum(SalaryComponent.objects.get_or_create(code=code, defaults={'name': name, 'percent_of_basic': pct})[1]
               for code, name, pct in COMPONENTS)
