from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('money-accounts', views.MoneyAccountViewSet)
# Cash & bank (the treasury module)
router.register('money-transfers', views.MoneyTransferViewSet)
router.register('treasury/statement-lines', views.BankStatementLineViewSet)

urlpatterns = [
    path('treasury/balances/', views.BalancesView.as_view(), name='treasury-balances'),
    path('treasury/cash-book/', views.CashBookView.as_view(), name='treasury-cash-book'),
    path('treasury/reconciliation/', views.BankReconciliationView.as_view(), name='treasury-reconciliation'),
    path('', include(router.urls)),
]
