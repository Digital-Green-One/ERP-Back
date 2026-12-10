from django.conf import settings
from django.db import models
from django.utils import timezone

from common.models import TenantModel


class Department(TenantModel):
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    parent = models.ForeignKey('self', on_delete=models.PROTECT, null=True, blank=True, related_name='children')
    head = models.ForeignKey('Employee', on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'code'], name='department_code_per_org'),
        ]

    def __str__(self):
        return self.name


class Designation(TenantModel):
    """Job title: Operator, Cashier, Supervisor, Accountant …"""
    name = models.CharField(max_length=200)
    description = models.CharField(max_length=300, blank=True, default='')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='designation_name_per_org'),
        ]

    def __str__(self):
        return self.name


class Shift(TenantModel):
    name = models.CharField(max_length=100)
    start_time = models.TimeField()
    end_time = models.TimeField()
    grace_minutes = models.PositiveIntegerField(default=10)   # later than start + grace = late
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['start_time']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='shift_name_per_org'),
        ]

    def __str__(self):
        return f"{self.name} ({self.start_time:%H:%M}–{self.end_time:%H:%M})"


class Employee(TenantModel):
    """
    A person who works for the company. A login (User) is optional: operators and helpers often have none.
    Pay details live here for the payroll module.
    """
    EMPLOYMENT_TYPES = [
        ('permanent', 'Permanent'),
        ('contract', 'Contract'),
        ('daily', 'Daily wage'),
        ('part_time', 'Part time'),
    ]
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('resigned', 'Resigned'),
        ('terminated', 'Terminated'),
    ]
    GENDERS = [('male', 'Male'), ('female', 'Female'), ('other', 'Other')]

    employee_code = models.CharField(max_length=30)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='employee_records')   # one per organization
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True, default='')
    phone = models.CharField(max_length=20, blank=True, default='')
    email = models.EmailField(blank=True, default='')
    national_id = models.CharField(max_length=50, blank=True, default='')
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=10, choices=GENDERS, blank=True, default='')
    address = models.TextField(blank=True, default='')
    emergency_contact = models.CharField(max_length=200, blank=True, default='')

    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='employees')
    designation = models.ForeignKey(Designation, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='employees')
    warehouse = models.ForeignKey('warehouse.Warehouse', on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='employees', help_text='Where they work (factory / shop)')
    manager = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='team')
    shift = models.ForeignKey(Shift, on_delete=models.SET_NULL, null=True, blank=True, related_name='employees')

    employment_type = models.CharField(max_length=20, choices=EMPLOYMENT_TYPES, default='permanent')
    joining_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active', db_index=True)
    exit_date = models.DateField(null=True, blank=True)
    exit_reason = models.CharField(max_length=300, blank=True, default='')

    # where salary goes
    bank_name = models.CharField(max_length=200, blank=True, default='')
    bank_account = models.CharField(max_length=100, blank=True, default='')
    mobile_wallet = models.CharField(max_length=20, blank=True, default='')
    notes = models.TextField(blank=True, default='')
    # facts that only one kind of company needs (licence number, badge, uniform size …): kept here, not as columns
    attributes = models.JSONField(default=dict, blank=True, help_text='Company-defined custom fields.')

    class Meta:
        ordering = ['employee_code']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'employee_code'], name='employee_employee_code_per_org'),
            models.UniqueConstraint(fields=['organization', 'user'], condition=models.Q(user__isnull=False),
                                    name='employee_user_per_org'),
        ]

    def __str__(self):
        return f"{self.employee_code} {self.full_name}"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()


class Holiday(TenantModel):
    date = models.DateField()
    name = models.CharField(max_length=200)

    class Meta:
        ordering = ['date']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'date'], name='holiday_date_per_org'),
        ]

    def __str__(self):
        return f"{self.date} {self.name}"


class Attendance(TenantModel):
    """One row per employee per day."""
    STATUS_CHOICES = [
        ('present', 'Present'),
        ('late', 'Late'),
        ('half_day', 'Half day'),
        ('absent', 'Absent'),
        ('leave', 'On leave'),
        ('holiday', 'Holiday'),
        ('weekly_off', 'Weekly off'),
    ]
    WORKED = ('present', 'late', 'half_day')
    SOURCES = [
        ('manual', 'Entered by HR'),
        ('self', 'Employee check-in'),
        ('production', 'Production run started'),
        ('device', 'Attendance device'),
        ('system', 'Day closing / leave'),
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='attendance')
    date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='present', db_index=True)
    shift = models.ForeignKey(Shift, on_delete=models.SET_NULL, null=True, blank=True, related_name='+')
    check_in = models.DateTimeField(null=True, blank=True)
    check_out = models.DateTimeField(null=True, blank=True)
    late_minutes = models.PositiveIntegerField(default=0)
    worked_minutes = models.PositiveIntegerField(default=0)
    source = models.CharField(max_length=20, choices=SOURCES, default='manual')
    note = models.CharField(max_length=300, blank=True, default='')
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')

    class Meta:
        ordering = ['-date', 'employee__employee_code']
        constraints = [models.UniqueConstraint(fields=['employee', 'date'], name='one_attendance_per_day')]

    def __str__(self):
        return f"{self.employee.employee_code} {self.date} {self.status}"


class LeaveType(TenantModel):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=20)
    days_per_year = models.DecimalField(max_digits=5, decimal_places=1, default=0)   # 0 = no yearly limit
    is_paid = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='leavetype_name_per_org'),
            models.UniqueConstraint(fields=['organization', 'code'], name='leavetype_code_per_org'),
        ]

    def __str__(self):
        return self.name


class LeaveRequest(TenantModel):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('cancelled', 'Cancelled'),
    ]

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name='leave_requests')
    leave_type = models.ForeignKey(LeaveType, on_delete=models.PROTECT, related_name='requests')
    start_date = models.DateField()
    end_date = models.DateField()
    days = models.DecimalField(max_digits=5, decimal_places=1, default=0)   # working days in the range
    reason = models.TextField(blank=True, default='')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending', db_index=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True, default='')
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')

    class Meta:
        ordering = ['-start_date', '-created_at']

    def __str__(self):
        return f"{self.employee.employee_code} {self.leave_type.code} {self.start_date}–{self.end_date}"
