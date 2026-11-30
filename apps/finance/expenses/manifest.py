from apps.core.system.registry import Entity, Feature, Module, Report, register

register(
    Module('expenses', 'Expenses', domain='finance', depends=('finance',),
           description='Rent, electricity, transport and other running costs, by category, '
                       'paid from a cash drawer, bank or wallet.'),
    Feature('expenses.in_daily_closing', 'Daily closing uses recorded expenses',
            description="A shop's cash expenses of the day are taken into its daily closing automatically "
                        "(when the accountant doesn't type a total)."),
    Report('expenses', 'Expenses', module='expenses', view='apps.finance.expenses.views.ExpenseReportView',
           url_name='report-expenses', filters=('date_from', 'date_to', 'warehouse'),
           group_by=('category', 'day', 'warehouse', 'payee', 'method'),
           description='Where the money went: by category, day, shop, payee or method.'),

    # permission entities: what access is granted on (actions come from the API routes)
    Entity('expenses.categories', 'Expense categories'),
    Entity('expenses.report', 'Expense report'),
    Entity('expenses.expenses', 'Expenses'),
)
