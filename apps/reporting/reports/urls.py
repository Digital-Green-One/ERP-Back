from django.urls import path
from . import views

urlpatterns = [
    path('reports/catalog/', views.ReportCatalogView.as_view(), name='report-catalog'),
    path('reports/dashboard/', views.DashboardView.as_view(), name='report-dashboard'),
    path('reports/sales/', views.SalesReportView.as_view(), name='report-sales'),
    path('reports/purchases/', views.PurchaseReportView.as_view(), name='report-purchases'),
    path('reports/profit-loss/', views.ProfitLossView.as_view(), name='report-profit-loss'),
    path('reports/stock-valuation/', views.StockValuationView.as_view(), name='report-stock-valuation'),
    path('reports/stock-ledger/', views.StockLedgerReportView.as_view(), name='report-stock-ledger'),
    path('reports/receivables/', views.ReceivablesView.as_view(), name='report-receivables'),
    path('reports/payables/', views.PayablesView.as_view(), name='report-payables'),
    path('reports/tax-summary/', views.TaxSummaryView.as_view(), name='report-tax-summary'),
    path('reports/production/', views.ProductionReportView.as_view(), name='report-production'),
]
