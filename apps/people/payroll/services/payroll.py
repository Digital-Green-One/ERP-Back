import calendar
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.core.system.services import feature_config, feature_enabled
from apps.finance.payments.models import MoneyAccount
from apps.finance.payments.services import PaymentService
from apps.people.hr.services import working_days
from apps.people.hr.models import Attendance, Employee, LeaveRequest
from common.events import publish
from common.sequences import next_number
from ..models import PayrollRun, Payslip, PayslipLine, PieceRate, SalaryAdvance, SalaryStructure
from .base import money


ZERO = Decimal('0')


def month_bounds(month):
    first = month.replace(day=1)
    return first, first.replace(day=calendar.monthrange(first.year, first.month)[1])


class PayrollService:

    @staticmethod
    def structure_for(employee, on_date):
        return (SalaryStructure.objects.filter(employee=employee, effective_from__lte=on_date)
                .prefetch_related('lines__component').order_by('-effective_from').first())

    @staticmethod
    @transaction.atomic
    def create_run(month, user=None):
        first, _ = month_bounds(month)
        if PayrollRun.objects.filter(month=first).exists():
            raise ValueError(f"There is already a payroll for {first:%B %Y}.")
        run = PayrollRun.objects.create(
            run_number=next_number('PR', PayrollRun, 'run_number'), month=first,
            created_by=user if getattr(user, 'is_authenticated', False) else None,
        )
        return PayrollService.compute(run.id)

    @staticmethod
    def _employees(first, last):
        """Everyone employed for at least one day of the month."""
        return (Employee.objects.filter(joining_date__lte=last)
                .filter(Q(status='active') | Q(exit_date__gte=first)).select_related('user'))

    @staticmethod
    @transaction.atomic
    def compute(run_id):
        """
        (Re)build the payslips of a draft run. Each employee keeps the same payslip (and its manual lines);
        only the computed lines are rebuilt. Payslips of people no longer on this payroll are removed.
        """
        run = PayrollRun.objects.select_for_update().get(id=run_id)
        if run.status != 'draft':
            raise ValueError('Only a draft payroll can be recalculated.')
        first, last = month_bounds(run.month)
        existing = {slip.employee_id: slip for slip in run.payslips.all()}
        kept = set()

        attendance = {r['employee']: r for r in Attendance.objects.filter(date__gte=first, date__lte=last)
                      .values('employee').annotate(
                          worked=Count('id', filter=Q(status__in=Attendance.WORKED)),
                          absent=Count('id', filter=Q(status='absent')),
                          late=Count('id', filter=Q(status='late')))}
        for employee in PayrollService._employees(first, last):
            structure = PayrollService.structure_for(employee, last)
            if structure is None:
                continue                      # no salary set up: not on this payroll
            slip = PayrollService._build_slip(run, employee, structure, first, last,
                                              attendance.get(employee.id, {}), existing.get(employee.id))
            PayrollService._apply_advances(slip, last)
            PayrollService._total(slip)
            kept.add(slip.id)
        run.payslips.exclude(id__in=kept).delete()
        run.computed_at = timezone.now()
        run.save(update_fields=['computed_at', 'updated_at'])
        return PayrollService._total_run(run)

    @staticmethod
    def _build_slip(run, employee, structure, first, last, att, slip=None):
        days_in_month = last.day
        employed_from = max(first, employee.joining_date)
        employed_to = min(last, employee.exit_date) if employee.exit_date else last
        employed_days = (employed_to - employed_from).days + 1
        unpaid_leave = PayrollService._unpaid_leave_days(employee, first, last)
        paid_leave = Attendance.objects.filter(employee=employee, date__gte=first, date__lte=last,
                                               status='leave').count() - unpaid_leave
        absent = att.get('absent', 0) if feature_enabled('payroll.absence_deduction') else 0

        facts = dict(
            structure=structure, pay_type=structure.pay_type, payment_method=structure.payment_method,
            days_in_month=days_in_month, days_worked=att.get('worked', 0), paid_leave_days=max(paid_leave, 0),
            unpaid_days=absent + unpaid_leave, late_days=att.get('late', 0), pieces=ZERO,
        )
        if slip is None:
            slip = Payslip.objects.create(run=run, employee=employee, **facts)
        else:
            for field, value in facts.items():
                setattr(slip, field, value)
            slip.save(update_fields=[*facts, 'updated_at'])
            slip.lines.filter(is_manual=False).delete()      # manual lines (bonus, fine …) stay
        lines = []
        add = lambda kind, code, name, amount: lines.append(
            PayslipLine(payslip=slip, kind=kind, code=code, name=name, amount=money(amount)))
        allowances = [(l.component.code, l.component.name, l.amount) for l in structure.lines.all()]
        share = Decimal(employed_days) / Decimal(days_in_month)

        if structure.pay_type == 'monthly':
            add('earning', 'BASIC', 'Basic', structure.basic * share)
            for code, name, amount in allowances:
                add('earning', code, name, amount * share)
            day_rate = (structure.basic + sum((a for *_, a in allowances), ZERO)) / Decimal(days_in_month)
            if slip.unpaid_days:
                add('deduction', 'ABSENCE', f"Unpaid days ({slip.unpaid_days})", day_rate * slip.unpaid_days)
            if feature_enabled('payroll.late_penalty'):
                per_day = int(feature_config('payroll.late_penalty').get('late_days_per_day') or 0)
                late_days_lost = slip.late_days // per_day if per_day > 0 else 0
                if late_days_lost:
                    add('deduction', 'LATE', f"Late {slip.late_days} times ({late_days_lost} day)",
                        day_rate * late_days_lost)
        elif structure.pay_type == 'daily':
            days = slip.days_worked + slip.paid_leave_days
            add('earning', 'WAGES', f"{days} day(s) × {structure.daily_rate}", structure.daily_rate * days)
            for code, name, amount in allowances:
                add('earning', code, name, amount)
        else:   # piece rate
            pieces, amount = PayrollService._piece_pay(employee, first, last)
            slip.pieces = pieces
            if pieces:
                add('earning', 'PIECES', f"{pieces.normalize()} piece(s)", amount)
            for code, name, amount in allowances:
                add('earning', code, name, amount)

        PayslipLine.objects.bulk_create([l for l in lines if l.amount])
        return slip

    @staticmethod
    def _unpaid_leave_days(employee, first, last):
        days = 0
        for leave in LeaveRequest.objects.filter(employee=employee, status='approved', leave_type__is_paid=False,
                                                 start_date__lte=last, end_date__gte=first):
            days += len(working_days(max(leave.start_date, first), min(leave.end_date, last)))
        return days

    @staticmethod
    def _piece_pay(employee, first, last):
        if not feature_enabled('payroll.piece_rate') or employee.user_id is None:
            return ZERO, ZERO
        from apps.scm.manufacturing.models import ProductionScan
        rates = {p.product_id: p.rate for p in PieceRate.objects.filter(is_active=True)}
        pieces = amount = ZERO
        produced = (ProductionScan.objects.filter(operator_id=employee.user_id, created_at__date__gte=first,
                                                  created_at__date__lte=last)
                    .values('run__product').annotate(qty=Sum('quantity')))
        for row in produced:
            pieces += row['qty']
            amount += row['qty'] * rates.get(row['run__product'], ZERO)
        return pieces, amount

    @staticmethod
    def _apply_advances(slip, last):
        """Plan this month's advance recovery (applied to the advances only when the run is approved)."""
        available = sum((l.amount for l in slip.lines.filter(kind='earning')), ZERO) - \
            sum((l.amount for l in slip.lines.filter(kind='deduction')), ZERO)
        for advance in SalaryAdvance.objects.filter(employee=slip.employee, status='open', date__lte=last) \
                .order_by('date', 'created_at'):
            take = min(advance.monthly_deduction, advance.outstanding, max(available, ZERO))
            if take <= 0:
                break
            PayslipLine.objects.create(payslip=slip, kind='deduction', code='ADVANCE',
                                       name=f"Advance {advance.advance_number}", amount=money(take), advance=advance)
            available -= take

    @staticmethod
    def _total(slip):
        lines = list(slip.lines.all())
        slip.gross = sum((l.amount for l in lines if l.kind == 'earning'), ZERO)
        slip.deductions = sum((l.amount for l in lines if l.kind == 'deduction'), ZERO)
        slip.advance_recovery = sum((l.amount for l in lines if l.code == 'ADVANCE'), ZERO)
        slip.net = slip.gross - slip.deductions
        slip.save(update_fields=['pieces', 'gross', 'deductions', 'advance_recovery', 'net', 'updated_at'])
        return slip

    @staticmethod
    def _total_run(run):
        sums = run.payslips.aggregate(gross=Sum('gross'), deductions=Sum('deductions'),
                                      advances=Sum('advance_recovery'), net=Sum('net'))
        run.total_gross = sums['gross'] or ZERO
        run.total_deductions = sums['deductions'] or ZERO
        run.total_advance_recovery = sums['advances'] or ZERO
        run.total_net = sums['net'] or ZERO
        run.save(update_fields=['total_gross', 'total_deductions', 'total_advance_recovery', 'total_net',
                                'updated_at'])
        return run

    @staticmethod
    @transaction.atomic
    def add_line(payslip_id, kind, name, amount, code='ADJUST'):
        """A bonus / fine / correction on a draft payslip; kept when the payroll is recalculated."""
        slip = Payslip.objects.select_for_update(of=('self',)).select_related('run').get(id=payslip_id)
        if slip.run.status != 'draft':
            raise ValueError('The payroll is approved: payslips can no longer change.')
        if kind not in ('earning', 'deduction'):
            raise ValueError("kind must be 'earning' or 'deduction'.")
        amount = money(amount)
        if amount <= 0:
            raise ValueError('The amount must be greater than zero.')
        PayslipLine.objects.create(payslip=slip, kind=kind, code=(code or 'ADJUST')[:30], name=name[:200],
                                   amount=amount, is_manual=True)
        PayrollService._total(slip)
        PayrollService._total_run(slip.run)
        return slip

    @staticmethod
    @transaction.atomic
    def remove_line(line_id):
        line = PayslipLine.objects.select_related('payslip__run').get(id=line_id)
        if line.payslip.run.status != 'draft':
            raise ValueError('The payroll is approved: payslips can no longer change.')
        if not line.is_manual:
            raise ValueError('Only lines added by hand can be removed; recalculate for the rest.')
        slip = line.payslip
        line.delete()
        PayrollService._total(slip)
        PayrollService._total_run(slip.run)
        return slip

    @staticmethod
    @transaction.atomic
    def approve(run_id, user):
        run = PayrollRun.objects.select_for_update().get(id=run_id)
        if run.status != 'draft':
            raise ValueError('This payroll is already approved.')
        if not run.payslips.exists():
            raise ValueError('There are no payslips: set up salary structures, then recalculate.')
        negative = run.payslips.filter(net__lt=0).select_related('employee').first()
        if negative:
            raise ValueError(f"{negative.employee.full_name}'s payslip is below zero ({negative.net}).")
        for line in PayslipLine.objects.filter(payslip__run=run, advance__isnull=False).select_related('advance'):
            advance = SalaryAdvance.objects.select_for_update().get(id=line.advance_id)
            advance.recovered += line.amount
            advance.status = 'closed' if advance.recovered >= advance.amount else 'open'
            advance.save(update_fields=['recovered', 'status', 'updated_at'])
        run.payslips.update(status='approved')
        run.status = 'approved'
        run.approved_by = user if getattr(user, 'is_authenticated', False) else None
        run.approved_at = timezone.now()
        run.save(update_fields=['status', 'approved_by', 'approved_at', 'updated_at'])
        publish('payroll.run_approved', run=run)
        return run

    @staticmethod
    @transaction.atomic
    def pay(run_id, user, payslip_ids=None, method=None, money_account_id=None):
        """Pay approved payslips (all, or the ones given): one salary payment each."""
        run = PayrollRun.objects.select_for_update().get(id=run_id)
        if run.status not in ('approved', 'partly_paid'):
            raise ValueError('Approve the payroll before paying it.')
        account = MoneyAccount.objects.get(id=money_account_id) if money_account_id else None
        slips = run.payslips.filter(status='approved').select_related('employee')
        if payslip_ids:
            slips = slips.filter(id__in=payslip_ids)
        paid = 0
        for slip in slips:
            if slip.net > 0:
                slip.payment = PaymentService.create(
                    'salary', slip.net, method or slip.payment_method, user, source='payroll',
                    reference=f"{run.run_number}/{slip.employee.employee_code}",
                    notes=f"Salary {run.month:%B %Y}: {slip.employee.full_name}",
                    money_account=account, warehouse_id=slip.employee.warehouse_id,
                )
            slip.status, slip.paid_at = 'paid', timezone.now()
            slip.save(update_fields=['payment', 'status', 'paid_at', 'updated_at'])
            paid += 1
        if not paid:
            raise ValueError('Nothing left to pay.')
        run.status = 'paid' if not run.payslips.exclude(status='paid').exists() else 'partly_paid'
        run.save(update_fields=['status', 'updated_at'])
        return run

    @staticmethod
    @transaction.atomic
    def delete_run(run_id):
        run = PayrollRun.objects.select_for_update().get(id=run_id)
        if run.status != 'draft':
            raise ValueError('Only a draft payroll can be deleted.')
        run.delete()
