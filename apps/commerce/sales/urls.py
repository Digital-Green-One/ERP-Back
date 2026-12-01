from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('customers', views.CustomerViewSet)
router.register('sales-orders', views.SalesOrderViewSet)
router.register('sales-returns', views.SalesReturnViewSet)
router.register('collections', views.CollectionViewSet, basename='collection')
router.register('customer-ledger', views.CustomerLedgerViewSet, basename='customer-ledger')

urlpatterns = [
    path('', include(router.urls)),
]
