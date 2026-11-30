from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('customer/orders', views.CustomerOrderViewSet, basename='portal-customer-order')
router.register('vendor/purchase-orders', views.VendorPurchaseOrderViewSet, basename='portal-vendor-po')

urlpatterns = [
    # Customer portal
    path('customer/profile/', views.CustomerProfileView.as_view(), name='portal-customer-profile'),
    path('customer/statement/', views.CustomerStatementView.as_view(), name='portal-customer-statement'),
    path('customer/ledger/', views.CustomerLedgerView.as_view(), name='portal-customer-ledger'),
    path('customer/payments/', views.CustomerPaymentsView.as_view(), name='portal-customer-payments'),
    path('customer/catalog/', views.CustomerCatalogView.as_view(), name='portal-customer-catalog'),
    path('customer/warehouses/', views.CustomerWarehousesView.as_view(), name='portal-customer-warehouses'),
    # Vendor portal
    path('vendor/profile/', views.VendorProfileView.as_view(), name='portal-vendor-profile'),
    path('vendor/statement/', views.VendorStatementView.as_view(), name='portal-vendor-statement'),
    path('vendor/payments/', views.VendorPaymentsView.as_view(), name='portal-vendor-payments'),
    path('', include(router.urls)),
]
