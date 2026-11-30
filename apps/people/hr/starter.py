"""What a new organization starts with in HR (also: manage.py seed_hr)."""
from datetime import time

from .models import Department, Designation, LeaveType, Shift

LEAVE_TYPES = [   # Bangladesh Labour Act defaults; change them in the app
    ('Casual leave', 'CL', 10, True),
    ('Sick leave', 'SL', 14, True),
    ('Annual (earned) leave', 'AL', 18, True),
    ('Maternity leave', 'ML', 112, True),
    ('Unpaid leave', 'UL', 0, False),
]
DEPARTMENTS = [('PROD', 'Production'), ('SALES', 'Sales & shops'), ('STORE', 'Store & warehouse'),
               ('ACC', 'Accounts'), ('ADMIN', 'Administration')]
DESIGNATIONS = ['Machine operator', 'Production supervisor', 'Cashier', 'Sales executive', 'Collector',
                'Store keeper', 'Accountant', 'HR officer', 'Manager', 'Helper']


def install(**_):
    """The usual departments, job titles, a day shift and leave types (skips ones that exist)."""
    n = 0
    for code, name in DEPARTMENTS:
        n += Department.objects.get_or_create(code=code, defaults={'name': name})[1]
    for name in DESIGNATIONS:
        n += Designation.objects.get_or_create(name=name)[1]
    n += Shift.objects.get_or_create(name='Day', defaults={
        'start_time': time(9), 'end_time': time(18), 'grace_minutes': 10,
        'is_default': not Shift.objects.filter(is_default=True).exists()})[1]
    for name, code, days, paid in LEAVE_TYPES:
        n += LeaveType.objects.get_or_create(code=code, defaults={
            'name': name, 'days_per_year': days, 'is_paid': paid})[1]
    return n
