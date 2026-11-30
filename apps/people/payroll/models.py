from django.conf import settings
from django.db import models

from common.tenancy import TenantMixin
from django.utils import timezone

from common.models import TenantModel


class SalaryComponent(TenantModel):
    """
    An allowance on top of basic: house rent, medical, transport, food …
    percent_of_basic > 0 = its default amount on a new salary is that share of basic.
    """
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=100)
    percent_of_basic = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['code']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'code'], name='salarycomponent_code_per_org'),
        ]

    def __str__(self):
        return self.name


class SalaryStructure(TenantModel):
    """
    What an employee is paid, from a date. A raise = a new structure; the old one stays as history.
    The payroll of a month uses the latest structure that started on or before the month's last day.
    """
    PAY_TYPES = [
        ('monthly', 'Monthly salary'),
        ('daily', 'Daily wage'),
        ('piece_rate', 'Piece rate'),
    ]
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('bank_transfer', 'Bank transfer'),
        ('mobile_banking', 'Mobile banking'),
    ]

    employee = models.ForeignKey('hr.Employee', on_delete=models.CASCADE, related_name='salary_structures')
    effective_from = models.DateField(default=timezone.localdate)
    pay_type = models.CharField(max_length=20, choices=PAY_TYPES, default='monthly')
    basic = models.DecimalField(max_digits=12, decimal_places=2, default=0)          # monthly
    daily_rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)     # daily wage
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='cash')
    notes = models.CharField(max_length=300, blank=True, default='')

    class Meta:
        ordering = ['employee__employee_code', '-effective_from']
        constraints = [models.UniqueConstraint(fields=['employee', 'effective_from'], name='one_salary_per_start')]

    def __str__(self):
        return f"{self.employee.employee_code} from {self.effective_from}"


class SalaryStructureLine(TenantMixin, models.Model):
    structure = models.ForeignKey(SalaryStructure, on_delete=models.CASCADE, related_name='lines')
    component = models.ForeignKey(SalaryComponent, on_delete=models.PROTECT, related_name='+')
    amount = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ['component__code']
        constraints = [models.UniqueConstraint(fields=['structure', 'component'], name='one_line_per_component')]


class PieceRate(TenantModel):
    """What an operator earns per finished piece of a product (feature payroll.piece_rate)."""
    product = models.OneToOneField('products.Product', on_delete=models.CASCADE, related_name='piece_rate')
    rate = models.DecimalField(max_digits=12, decimal_places=4)
    is_active = models.BooleanField(default=True)

    def __str__(self):
        return f"{self.product.sku}: {self.rate}"


class SalaryAdvance(TenantModel):
    """Money paid to an employee before payday, taken back from their payslips."""
    STATUS_CHOICES = [('open', 'Being recovered'), ('closed', 'Recovered')]

    advance_number = models.CharField(max_length=50)
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='salary_advances')
    date = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    monthly_deduction = models.DecimalField(max_digits=12, decimal_places=2)   # taken from each payslip
    recovered = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='open', db_index=True)
    reason = models.CharField(max_length=300, blank=True, default='')
    payment = models.OneToOneField('finance.Payment', on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='salary_advance')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta:
        ordering = ['-date', '-created_at']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'advance_number'], name='salaryadvance_advance_number_per_org'),
        ]

    def __str__(self):
        return f"{self.advance_number} {self.employee.employee_code} {self.amount}"

    @property
    def outstanding(self):
        return self.amount - self.recovered


class PayrollRun(TenantModel):
    """One month's payroll: draft (computed, adjustable) → approved (owed; posted) → paid."""
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('approved', 'Approved'),
        ('partly_paid', 'Partly paid'),
        ('paid', 'Paid'),
    ]

    run_number = models.CharField(max_length=50)
    month = models.DateField(help_text='First day of the month')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft', db_index=True)
    total_gross = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_deductions = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_advance_recovery = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    total_net = models.DecimalField(max_digits=15, decimal_places=2, default=0)
    computed_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    approved_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True, default='')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='+')

    class Meta:
        ordering = ['-month']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'run_number'], name='payrollrun_run_number_per_org'),
            models.UniqueConstraint(fields=['organization', 'month'], name='payrollrun_month_per_org'),
        ]

    def __str__(self):
        return f"{self.run_number} {self.month:%Y-%m}"


class Payslip(TenantModel):
    STATUS_CHOICES = [('draft', 'Draft'), ('approved', 'Approved'), ('paid', 'Paid')]

    run = models.ForeignKey(PayrollRun, on_delete=models.CASCADE, related_name='payslips')
    employee = models.ForeignKey('hr.Employee', on_delete=models.PROTECT, related_name='payslips')
    structure = models.ForeignKey(SalaryStructure, on_delete=models.PROTECT, null=True, related_name='+')
    pay_type = models.CharField(max_length=20, default='monthly')
    payment_method = models.CharField(max_length=20, default='cash')
    # what the month looked like (from HR attendance)
    days_in_month = models.PositiveIntegerField(default=0)
    days_worked = models.PositiveIntegerField(default=0)
    paid_leave_days = models.PositiveIntegerField(default=0)
    unpaid_days = models.PositiveIntegerField(default=0)       # absent + unpaid leave
    late_days = models.PositiveIntegerField(default=0)
    pieces = models.DecimalField(max_digits=15, decimal_places=3, default=0)
    # money
    gross = models.DecimalField(max_digits=12, decimal_places=2, default=0)            # all earnings
    deductions = models.DecimalField(max_digits=12, decimal_places=2, default=0)       # all deductions
    advance_recovery = models.DecimalField(max_digits=12, decimal_places=2, default=0)  # part of deductions
    net = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft', db_index=True)
    payment = models.OneToOneField('finance.Payment', on_delete=models.PROTECT, null=True, blank=True,
                                   related_name='payslip')
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['employee__employee_code']
        constraints = [models.UniqueConstraint(fields=['run', 'employee'], name='one_payslip_per_month')]

    def __str__(self):
        return f"{self.run.run_number} {self.employee.employee_code} {self.net}"


class PayslipLine(TenantMixin, models.Model):
    KINDS = [('earning', 'Earning'), ('deduction', 'Deduction')]

    payslip = models.ForeignKey(Payslip, on_delete=models.CASCADE, related_name='lines')
    kind = models.CharField(max_length=10, choices=KINDS)
    code = models.CharField(max_length=30)          # BASIC, HOUSE, PIECES, ABSENCE, LATE, ADVANCE, or a manual one
    name = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    is_manual = models.BooleanField(default=False)  # added by hand in draft (bonus, fine …); kept on recompute
    advance = models.ForeignKey(SalaryAdvance, on_delete=models.PROTECT, null=True, blank=True, related_name='+')

    class Meta:
        ordering = ['-kind', 'id']    # earnings first

    def __str__(self):
        return f"{self.code} {self.amount}"
