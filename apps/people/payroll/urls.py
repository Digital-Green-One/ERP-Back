from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('payroll/components', views.SalaryComponentViewSet)
router.register('payroll/salaries', views.SalaryStructureViewSet)
router.register('payroll/piece-rates', views.PieceRateViewSet)
router.register('payroll/advances', views.SalaryAdvanceViewSet)
router.register('payroll/runs', views.PayrollRunViewSet)
router.register('payroll/payslips', views.PayslipViewSet)

urlpatterns = [
    path('payroll/me/payslips/', views.MyPayslipsView.as_view(), name='payroll-my-payslips'),
    path('reports/payroll-summary/', views.PayrollSummaryView.as_view(), name='report-payroll-summary'),
    path('', include(router.urls)),
]
