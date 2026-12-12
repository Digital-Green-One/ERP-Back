from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('accounting/accounts', views.AccountViewSet)
router.register('accounting/journal-entries', views.JournalEntryViewSet)
router.register('accounting/fiscal-years', views.FiscalYearViewSet)

urlpatterns = [
    path('accounting/mappings/', views.AccountMappingView.as_view(), name='accounting-mappings'),
    path('reports/trial-balance/', views.TrialBalanceView.as_view(), name='report-trial-balance'),
    path('reports/income-statement/', views.IncomeStatementView.as_view(), name='report-income-statement'),
    path('reports/balance-sheet/', views.BalanceSheetView.as_view(), name='report-balance-sheet'),
    path('reports/ledger-check/', views.ReconciliationView.as_view(), name='report-ledger-check'),
    path('', include(router.urls)),
]
