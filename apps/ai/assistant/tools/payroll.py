"""Payroll: runs, payslips and advances (sensitive: only offered to roles that hold the permission)."""
from .engine import ID, P, Tool


TOOLS = (
    Tool('list_payroll_runs', 'Monthly payroll runs and their status (draft | approved | paid) with totals.',
         '/payroll/runs/', (P('status', 'Run status'),), paged=True),
    Tool('list_payslips', 'Payslips, optionally of one run or one employee.', '/payroll/payslips/',
         (ID('run_id', 'Run id from list_payroll_runs', api='run'), ID('employee_id', 'Only this employee', api='employee'),
          P('status', 'Payslip status')), paged=True),
    Tool('list_salary_advances', 'Salary advances given to employees and how much of each is still to be recovered.',
         '/payroll/advances/', (ID('employee_id', 'Only this employee', api='employee'), P('status', 'Advance status')),
         paged=True),
)
