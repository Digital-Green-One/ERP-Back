from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('warehouses', views.WarehouseViewSet)
router.register('stock-adjustments', views.StockAdjustmentViewSet)
router.register('stock-transfers', views.StockTransferViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
