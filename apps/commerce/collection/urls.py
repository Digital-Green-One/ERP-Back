# apps/commerce/collection/urls.py

from django.urls import path, include
from rest_framework.routers import DefaultRouter
from . import views

router = DefaultRouter()
router.register('collections', views.DailyCollectionViewSet, basename='collection')
router.register('daily-closings', views.DailyClosingViewSet, basename='daily-closing')

urlpatterns = [
    path('', include(router.urls)),
]