from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('categories', views.CategoryViewSet)
router.register('products', views.ProductViewSet)
router.register('inventory', views.InventoryViewSet)
router.register('inventory-ledger', views.InventoryLedgerViewSet, basename='inventory-ledger')
router.register('monthly-stock-closings', views.MonthlyStockClosingViewSet, basename='monthly-stock-closing')
router.register('low-stock-alerts', views.LowStockAlertViewSet, basename='lowstock')


urlpatterns = [
    path('', include(router.urls)),
]
