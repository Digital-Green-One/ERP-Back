from django.contrib import admin

from .models import PayrollRun, Payslip, PayslipLine, PieceRate, SalaryAdvance, SalaryComponent, SalaryStructure


class ReadOnly(admin.ModelAdmin):
    """Payroll is changed through the API, which keeps advances, payments and the ledger in step."""

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class PayslipLineInline(admin.TabularInline):
    model = PayslipLine
    extra = 0
    readonly_fields = ('kind', 'code', 'name', 'amount', 'is_manual')
    has_add_permission = ReadOnly.has_add_permission
    has_delete_permission = ReadOnly.has_delete_permission


@admin.register(PayrollRun)
class PayrollRunAdmin(ReadOnly):
    list_display = ('run_number', 'month', 'status', 'total_gross', 'total_deductions', 'total_net', 'approved_by')


@admin.register(Payslip)
class PayslipAdmin(ReadOnly):
    list_display = ('run', 'employee', 'pay_type', 'gross', 'deductions', 'net', 'status')
    list_filter = ('run', 'status', 'pay_type')
    search_fields = ('employee__employee_code', 'employee__first_name', 'employee__last_name')
    inlines = [PayslipLineInline]


@admin.register(SalaryAdvance)
class SalaryAdvanceAdmin(ReadOnly):
    list_display = ('advance_number', 'employee', 'date', 'amount', 'recovered', 'status')
    list_filter = ('status',)


admin.site.register([SalaryComponent, SalaryStructure, PieceRate])
