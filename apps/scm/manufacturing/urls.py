from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('bom', views.BOMViewSet)
router.register('production-batches', views.ProductionBatchViewSet)
router.register('machines', views.MachineViewSet)
router.register('production-runs', views.ProductionRunViewSet)
router.register('production-mismatches', views.ProductionMismatchViewSet)

urlpatterns = [
    path('production/live/', views.LiveProductionView.as_view(), name='production-live'),
    path('', include(router.urls)),
]
