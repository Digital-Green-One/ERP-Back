from django.urls import path, include
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('hr/departments', views.DepartmentViewSet)
router.register('hr/designations', views.DesignationViewSet)
router.register('hr/shifts', views.ShiftViewSet)
router.register('hr/holidays', views.HolidayViewSet)
router.register('hr/leave-types', views.LeaveTypeViewSet)
router.register('hr/employees', views.EmployeeViewSet)
router.register('hr/attendance', views.AttendanceViewSet)
router.register('hr/leave-requests', views.LeaveRequestViewSet)

urlpatterns = [
    path('hr/me/', views.MyHRView.as_view(), name='hr-me'),
    path('hr/me/check-in/', views.MyCheckInView.as_view(), name='hr-me-check-in'),
    path('hr/me/check-out/', views.MyCheckOutView.as_view(), name='hr-me-check-out'),
    path('hr/me/leave-requests/', views.MyLeaveRequestView.as_view(), name='hr-me-leave'),
    path('hr/me/leave-requests/<uuid:pk>/cancel/', views.MyLeaveCancelView.as_view(), name='hr-me-leave-cancel'),
    path('reports/attendance-summary/', views.AttendanceSummaryView.as_view(), name='report-attendance-summary'),
    path('reports/headcount/', views.HeadcountView.as_view(), name='report-headcount'),
    path('', include(router.urls)),
]
