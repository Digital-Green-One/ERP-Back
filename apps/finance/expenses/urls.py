from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('expense-categories', views.ExpenseCategoryViewSet)
router.register('expenses', views.ExpenseViewSet)

urlpatterns = [
    path('reports/expenses/', views.ExpenseReportView.as_view(), name='report-expenses'),
    path('', include(router.urls)),
]
