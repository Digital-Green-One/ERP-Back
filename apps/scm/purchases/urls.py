from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('suppliers', views.SupplierViewSet)
router.register('purchase-orders', views.PurchaseOrderViewSet)
router.register('goods-receipts', views.GoodsReceiptViewSet)
router.register('purchase-returns', views.PurchaseReturnViewSet)

urlpatterns = [
    path('', include(router.urls)),
]
