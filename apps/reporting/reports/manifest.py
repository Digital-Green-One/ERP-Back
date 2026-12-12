from apps.core.system.registry import Entity, Module, Report, register

VIEWS = 'apps.reporting.reports.views.'
PERIOD = ('date_from', 'date_to')

register(
    Module('reports', 'Reports', domain='reporting',
           description='Dashboard and reports; each report is shown only while the module it reads from is on.'),

    # Reports whose views live here. Modules added later declare their own reports in their manifest.
    Report('dashboard', 'Dashboard', module='reports', view=VIEWS + 'DashboardView', url_name='report-dashboard',
           description="Today's sales and profit, dues, payables, stock value, low stock, production."),
    Report('sales', 'Sales', module='sales', view=VIEWS + 'SalesReportView', url_name='report-sales',
           filters=PERIOD + ('warehouse', 'channel'), group_by=('day', 'product', 'customer', 'channel', 'staff')),
    Report('purchases', 'Purchases', module='purchases', view=VIEWS + 'PurchaseReportView',
           url_name='report-purchases', filters=PERIOD, group_by=('supplier', 'product', 'day')),
    Report('profit-loss', 'Profit & Loss', module='sales', view=VIEWS + 'ProfitLossView',
           url_name='report-profit-loss', filters=PERIOD + ('warehouse',)),
    Report('stock-valuation', 'Stock Valuation', module='products', view=VIEWS + 'StockValuationView',
           url_name='report-stock-valuation', filters=('warehouse',)),
    Report('stock-ledger', 'Monthly Stock Ledger', module='products', view=VIEWS + 'StockLedgerReportView',
           url_name='report-stock-ledger', filters=('month', 'warehouse', 'product')),
    Report('receivables', 'Customer Dues (Aging)', module='sales', view=VIEWS + 'ReceivablesView',
           url_name='report-receivables'),
    Report('payables', 'Supplier Payables (Aging)', module='purchases', view=VIEWS + 'PayablesView',
           url_name='report-payables'),
    Report('tax-summary', 'Sales tax summary', module='sales', view=VIEWS + 'TaxSummaryView',
           url_name='report-tax-summary', filters=PERIOD + ('warehouse', 'channel'), section='accounting',
           description='Sales tax by rate for the period, with the tax the ledger says was collected and is still owed.'),
    Report('production', 'Production', module='manufacturing', view=VIEWS + 'ProductionReportView',
           url_name='report-production', filters=PERIOD),
    Report('production-live', 'Live Production', module='manufacturing',
           view='apps.scm.manufacturing.views.LiveProductionView', url_name='production-live',
           filters=('warehouse_id',)),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('reports.dashboard', 'Dashboard'),
    Entity('reports.payables', 'Payables report'),
    Entity('reports.production', 'Production report'),
    Entity('reports.profit_loss', 'Profit & loss report'),
    Entity('reports.purchases', 'Purchase report'),
    Entity('reports.receivables', 'Receivables report'),
    Entity('reports.sales', 'Sales report'),
    Entity('reports.stock_ledger', 'Stock ledger report'),
    Entity('reports.stock_valuation', 'Stock valuation report'),
    Entity('reports.tax_summary', 'Sales tax summary'),
)
