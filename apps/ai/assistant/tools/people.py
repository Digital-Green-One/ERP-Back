"""People: employees, attendance and leave."""
from .engine import ID, P, QUERY, Tool


TOOLS = (
    Tool('list_employees', 'Employees. Search by code, name, phone or email.', '/hr/employees/',
         (QUERY, P('status', 'active | on_leave | left (as the ERP names them)'),
          ID('department_id', 'Only this department', api='department'),
          ID('warehouse_id', 'Only this shop', api='warehouse')), paged=True),
    Tool('get_attendance', 'Daily attendance rows. status: present | late | half_day | absent | leave | holiday | '
                           'weekly_off. For a month per employee use get_report with report=attendance-summary.',
         '/hr/attendance/', (P('date', 'One day, YYYY-MM-DD'), P('date_from', 'From date', api='date__gte'),
                             P('date_to', 'To date', api='date__lte'), ID('employee_id', 'Only this employee', api='employee'),
                             P('status', 'Attendance status')), paged=True),
    Tool('list_leave_requests', 'Leave requests. status: pending | approved | rejected | cancelled.',
         '/hr/leave-requests/', (P('status', 'Request status'), ID('employee_id', 'Only this employee', api='employee')),
         paged=True),
)
