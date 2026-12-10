from django.db.models import Count
from django.utils import timezone

from ..models import Employee


def headcount():
    """Active employees by department, site, job title and employment type."""
    active = Employee.objects.filter(status='active')
    group = lambda field: list(active.values(field).annotate(count=Count('id')).order_by('-count'))
    return {
        'active': active.count(),
        'left_this_year': Employee.objects.exclude(status='active').filter(
            exit_date__year=timezone.localdate().year).count(),
        'by_department': group('department__name'),
        'by_site': group('warehouse__name'),
        'by_designation': group('designation__name'),
        'by_employment_type': group('employment_type'),
    }
