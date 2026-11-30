"""What a new organization starts with in expenses (also: manage.py seed_expense_categories)."""
from .models import ExpenseCategory

CATEGORIES = [
    ('Rent', 'Shop, factory and office rent'),
    ('Electricity', 'Electricity bills'),
    ('Utilities', 'Water, gas, internet, phone'),
    ('Transport', 'Delivery, freight, fuel, vehicle'),
    ('Salaries & wages', 'Paid outside payroll'),
    ('Repairs & maintenance', 'Machines, building, equipment'),
    ('Office & supplies', 'Stationery, cleaning, small items'),
    ('Tea & entertainment', 'Tea, snacks, guests'),
    ('Bank charges', 'Fees and charges'),
    ('Other', 'Anything else'),
]


def install(**_):
    """The usual expense categories (skips ones that exist). Returns how many were made."""
    return sum(ExpenseCategory.objects.get_or_create(name=name, defaults={'description': description})[1]
               for name, description in CATEGORIES)
