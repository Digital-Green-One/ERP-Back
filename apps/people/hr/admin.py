from django.contrib import admin

from .models import Attendance, Department, Designation, Employee, Holiday, LeaveRequest, LeaveType, Shift


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ('employee_code', 'first_name', 'last_name', 'department', 'designation', 'warehouse',
                    'employment_type', 'status', 'user')
    list_filter = ('status', 'department', 'designation', 'warehouse', 'employment_type')
    search_fields = ('employee_code', 'first_name', 'last_name', 'phone', 'email', 'national_id')


@admin.register(Attendance)
class AttendanceAdmin(admin.ModelAdmin):
    date_hierarchy = 'date'
    list_display = ('date', 'employee', 'status', 'check_in', 'check_out', 'late_minutes', 'worked_minutes', 'source')
    list_filter = ('status', 'source', 'employee__department')
    search_fields = ('employee__employee_code', 'employee__first_name', 'employee__last_name')


@admin.register(LeaveRequest)
class LeaveRequestAdmin(admin.ModelAdmin):
    list_display = ('employee', 'leave_type', 'start_date', 'end_date', 'days', 'status', 'decided_by')
    list_filter = ('status', 'leave_type')
    search_fields = ('employee__employee_code', 'employee__first_name', 'employee__last_name')


admin.site.register([Department, Designation, Shift, Holiday, LeaveType])
