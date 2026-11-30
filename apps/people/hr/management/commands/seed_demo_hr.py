from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from common.commands import OrganizationCommand
from common.events import publish
from apps.core.accounts.models import User
from apps.finance.payments.models import MoneyAccount
from apps.scm.warehouse.models import Warehouse
from apps.people.hr.attendance import AttendanceService
from apps.people.hr.calendar import day_kind, working_days
from apps.people.hr.leave import LeaveService
from apps.people.hr.models import Attendance, Department, Designation, Employee, Holiday, LeaveType
from apps.people.hr.services import EmployeeService
from apps.people.payroll.models import SalaryComponent, SalaryStructure, SalaryStructureLine
from apps.people.payroll.services import AdvanceService, PayrollService

D = Decimal

# A few weeks of demo HR (needs seed_hr, seed_payroll, seed_warehouses and seed_accounts first).
# first name, last name, phone, department, designation, employment type, pay (basic or daily rate),
# how it is paid, login email (optional), months employed
EMPLOYEES = [
    ('Tanvir', 'Rahman', '01711000001', 'ADMIN', 'Manager', 'permanent', 90000, 'bank_transfer', 'owner@erp.com', 60),
    ('Nusrat', 'Jahan', '01711000002', 'ADMIN', 'HR officer', 'permanent', 45000, 'bank_transfer', 'hr@erp.com', 30),
    ('Jamal', 'Mia', '01711000003', 'ACC', 'Accountant', 'permanent', 42000, 'bank_transfer', 'accountant@erp.com', 24),
    ('Sabbir', 'Ahmed', '01711000004', 'SALES', 'Manager', 'permanent', 70000, 'bank_transfer', 'manager@erp.com', 36),
    ('Shamima', 'Akter', '01711000006', 'SALES', 'Sales executive', 'permanent', 32000, 'bank_transfer', 'sales@erp.com', 14),
    ('Mizanur', 'Rahman', '01711000007', 'SALES', 'Collector', 'permanent', 30000, 'mobile_banking', None, 9),
    ('Kamrul', 'Hasan', '01711000009', 'STORE', 'Store keeper', 'daily', 800, 'cash', None, 20),
    ('Rina', 'Begum', '01711000011', 'STORE', 'Helper', 'daily', 650, 'cash', None, 6),
]
HOUSE_PERCENT = D('50')
MEDICAL, TRANSPORT = D('1500'), D('2000')


def at(day, hour, minute):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


class Command(OrganizationCommand):
    help = ('Seed demo HR: employees with salaries, two months of attendance, leave requests, '
            'last month\'s payroll (paid) and a salary advance')

    @transaction.atomic
    def handle(self, *args, **options):
        if Employee.objects.exists():
            self.stdout.write('  There are employees already: no demo HR data added.')
            return
        owner = User.objects.filter(email='owner@erp.com').first()
        today = timezone.localdate()
        this_month = today.replace(day=1)
        prev_last = this_month - timedelta(days=1)
        prev_first = prev_last.replace(day=1)

        shop = Warehouse.objects.order_by('created_at').first()

        # ── money: what the company has before the payroll month starts (so the books show a sensible balance sheet) ──
        for code, amount in (('BANK-MAIN', D('2500000')), ('CASH-MAIN', D('150000')), ('MOBILE-MAIN', D('250000'))):
            account = MoneyAccount.objects.filter(code=code, opening_balance=0).first()
            if account:
                account.opening_balance = amount
                account.save(update_fields=['opening_balance', 'updated_at'])
                publish('finance.money_account_saved', account=account)

        # ── people and their pay ──
        components = {c.code: c for c in SalaryComponent.objects.all()}
        staff = []
        for first, last, phone, dept, title, kind, pay, method, email, months in EMPLOYEES:
            user = User.objects.filter(email=email).first() if email else None
            employee = EmployeeService.create(
                first_name=first, last_name=last, phone=phone, email=f"{first}.{last}@example.com".lower(),
                department=Department.objects.get(code=dept), designation=Designation.objects.get(name=title),
                warehouse=shop, employment_type=kind, user=user,
                joining_date=prev_first - timedelta(days=30 * months),
                bank_name='Dutch-Bangla Bank' if method == 'bank_transfer' else '',
                bank_account=f"1011{phone[-7:]}" if method == 'bank_transfer' else '',
                mobile_wallet=phone if method == 'mobile_banking' else '',
            )
            monthly = kind != 'daily'
            structure = SalaryStructure.objects.create(
                employee=employee, effective_from=employee.joining_date, pay_type='monthly' if monthly else 'daily',
                basic=D(pay) if monthly else 0, daily_rate=0 if monthly else D(pay), payment_method=method,
            )
            if monthly and kind == 'permanent':
                for code, amount in (('HOUSE', D(pay) * HOUSE_PERCENT / 100), ('MEDICAL', MEDICAL),
                                     ('TRANSPORT', TRANSPORT)):
                    SalaryStructureLine.objects.create(structure=structure, component=components[code], amount=amount)
            staff.append(employee)
            self.stdout.write(f"  {employee.employee_code} {employee.full_name} ({title})")

        # ── a company holiday in last month, then leave ──
        holiday = prev_first + timedelta(days=19)
        if day_kind(holiday) == 'working':
            Holiday.objects.create(date=holiday, name='Company anniversary')

        def next_working(day):
            while day_kind(day) != 'working':
                day += timedelta(days=1)
            return day

        casual, sick = LeaveType.objects.get(code='CL'), LeaveType.objects.get(code='SL')
        first_day = next_working(prev_first + timedelta(days=8))
        leave = LeaveService.request(staff[4], casual.id, first_day, next_working(first_day + timedelta(days=1)),
                                     'Family function', user=owner)
        LeaveService.approve(leave.id, owner, 'Enjoy')
        sick_day = next_working(prev_first + timedelta(days=14))
        leave = LeaveService.request(staff[5], sick.id, sick_day, sick_day, 'Fever', user=owner)
        LeaveService.approve(leave.id, owner)
        upcoming = next_working(today + timedelta(days=3))
        LeaveService.request(staff[7], casual.id, upcoming, next_working(upcoming + timedelta(days=1)),
                             'Visiting home', user=owner)                                 # waiting for a decision
        rejected = LeaveService.request(staff[3], casual.id, next_working(today + timedelta(days=10)),
                                        next_working(today + timedelta(days=10)), 'Personal', user=owner)
        LeaveService.reject(rejected.id, owner, 'Busy week: please move it')

        # ── attendance: last month and this month; today people are checking in (nobody is absent yet) ──
        day = prev_first
        while day <= today:
            if day_kind(day) == 'working':
                for n, employee in enumerate(staff):
                    if Attendance.objects.filter(employee=employee, date=day).exists():
                        continue                                   # on leave
                    r = (n * 7 + day.toordinal()) % 23
                    if r == 0:
                        continue                                   # absent: closed below (today: not in yet)
                    arrive = (9, 20 + r) if r in (1, 2) else (8, 40 + r % 12)     # a few late mornings
                    AttendanceService.check_in(employee, at=at(day, *arrive), source='manual')
                    if day < today:
                        AttendanceService.check_out(employee, at=at(day, 18, r % 25))
            if day < today:
                AttendanceService.close_day(day, owner)
            day += timedelta(days=1)

        # ── last month's payroll: calculated, approved and paid ──
        run = PayrollService.create_run(prev_first, owner)
        PayrollService.approve(run.id, owner)
        PayrollService.pay(run.id, owner)
        self.stdout.write(f"  Payroll {run.run_number} for {prev_first:%B %Y} paid")

        # ── a salary advance (recovered from next month's payslip) ──
        AdvanceService.give(staff[6].id, D('6000'), D('2000'), 'cash', owner, 'Medical expenses',
                            on=today - timedelta(days=3))

        self.stdout.write(self.style.SUCCESS('Demo HR data seeded!'))
