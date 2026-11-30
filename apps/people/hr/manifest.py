from apps.core.system.registry import Entity, Feature, Module, Report, register

register(
    Module('hr', 'HR: employees, attendance, leave', domain='people',
           description='Employee records, departments and job titles, shifts and holidays, daily attendance '
                       '(automatic from production runs), leave requests and balances.'),
    Feature('hr.auto_attendance', 'Check in automatically from work',
            description='An operator starting a production run is checked in '
                        '(if their login is linked to an employee).'),
    Feature('hr.weekly_off', 'Weekly off days', config={'days': ['friday']},
            description='Days nobody works (e.g. ["friday"] or ["friday", "saturday"]): not counted as absence '
                        'or leave.'),
    Feature('hr.leave_over_balance', 'Allow leave beyond the yearly balance', default=False,
            description='On = a leave request may ask for more days than are left this year.'),
    Feature('hr.disable_login_on_exit', 'Switch off the login of people who leave',
            description='When an employee resigns or is terminated, their login stops working.'),
    Report('attendance-summary', 'Attendance summary', module='hr', view='apps.people.hr.views.AttendanceSummaryView',
           url_name='report-attendance-summary', filters=('month', 'department', 'warehouse'),
           description='Per employee for a month: present, late, absent, leave, hours worked.'),
    Report('headcount', 'Headcount', module='hr', view='apps.people.hr.views.HeadcountView',
           url_name='report-headcount',
           description='Active employees by department, site, job title and employment type.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('hr.attendance_summary', 'Attendance summary'),
    Entity('hr.attendance', 'Attendance'),
    Entity('hr.departments', 'Departments'),
    Entity('hr.designations', 'Designations'),
    Entity('hr.employees', 'Employees'),
    Entity('hr.headcount', 'Headcount report'),
    Entity('hr.holidays', 'Holidays'),
    Entity('hr.leave_requests', 'Leave requests'),
    Entity('hr.leave_types', 'Leave types'),
    Entity('hr.shifts', 'Shifts'),
)
