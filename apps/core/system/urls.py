from django.urls import path, include
from rest_framework.routers import SimpleRouter

from . import views

router = SimpleRouter()
router.register('system/modules', views.ModuleViewSet, basename='system-module')
router.register('system/features', views.FeatureViewSet, basename='system-feature')

urlpatterns = [
    path('system/manifest/', views.ManifestView.as_view(), name='system-manifest'),
    path('', include(router.urls)),
]
