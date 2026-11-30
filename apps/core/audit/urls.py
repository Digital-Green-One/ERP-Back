# Served under /api/v1/auth/ — the same addresses as when these lived in the accounts app.
from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter(trailing_slash=True)
router.include_root_view = False
router.register('audit-logs', views.AuditLogViewSet, basename='auditlog')
router.register('change-logs', views.ChangeLogViewSet, basename='changelog')

urlpatterns = [
    path('my-activity/', views.MyActivityView.as_view(), name='my-activity'),
    path('log-retention/', views.LogRetentionView.as_view(), name='log-retention'),
    path('', include(router.urls)),
]
