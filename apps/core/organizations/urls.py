from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('platform/organizations', views.PlatformOrganizationViewSet, basename='platform-organization')

urlpatterns = [
    path('organization/', views.CurrentOrganizationView.as_view(), name='current-organization'),
    path('organization/setup/', views.SetupView.as_view(), name='organization-setup'),
    path('organization/public/', views.PublicOrganizationView.as_view(), name='organization-public'),
    path('', include(router.urls)),
]
