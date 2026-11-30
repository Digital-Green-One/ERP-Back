from apps.core.system.registry import Entity, Feature, Module, Report, register

register(
    Module('payroll', 'Payroll', domain='people', depends=('hr', 'finance'),
           description='Salary structures (monthly, daily, piece rate), monthly payroll from attendance and leave, '
                       'payslips, salary advances; salaries paid through money accounts and posted to the ledger.'),
    Feature('payroll.absence_deduction', 'Deduct absent days',
            description='Monthly salaries lose a day’s pay for every absent day (unpaid leave is always deducted).'),
    Feature('payroll.late_penalty', 'Deduct for coming late', default=False, config={'late_days_per_day': 3},
            description='Every N late days cost one day’s pay (monthly salaries).'),
    Feature('payroll.piece_rate', 'Pay operators per piece', requires=('manufacturing',),
            description="Piece-rate employees earn each product's rate for every piece they scanned in production."),
    Report('payroll-summary', 'Payroll summary', module='payroll', view='apps.people.payroll.views.PayrollSummaryView',
           url_name='report-payroll-summary',
           description='Gross, deductions and net pay per month; the latest month by department.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('payroll.runs', 'Payroll runs'),
    Entity('payroll.summary', 'Payroll summary report'),
    Entity('payroll.payslips', 'Payslips'),
    Entity('payroll.piece_rates', 'Piece rates'),
    Entity('payroll.advances', 'Salary advances'),
    Entity('payroll.components', 'Salary components'),
    Entity('payroll.salaries', 'Salaries'),
)
