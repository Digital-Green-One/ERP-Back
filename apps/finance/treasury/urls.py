from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('money-transfers', views.MoneyTransferViewSet)

urlpatterns = [
    path('treasury/balances/', views.BalancesView.as_view(), name='treasury-balances'),
    path('treasury/cash-book/', views.CashBookView.as_view(), name='treasury-cash-book'),
    path('', include(router.urls)),
]
