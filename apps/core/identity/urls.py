from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView
from . import views

router = DefaultRouter()
router.register('users', views.UserViewSet)
router.register('roles', views.RoleViewSet)
router.register('access-groups', views.AccessGroupViewSet)

urlpatterns = [
    path('login/', views.LoginView.as_view(), name='login'),
    path('register/', views.RegisterView.as_view(), name='register'),
    path('refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('logout/', views.LogoutView.as_view(), name='logout'),
    path('switch-organization/', views.SwitchOrganizationView.as_view(), name='switch-organization'),
    path('profile/', views.ProfileView.as_view(), name='profile'),
    path('permissions/', views.PermissionCatalogView.as_view(), name='permission-catalog'),
    path('change-password/', views.ChangePasswordView.as_view(), name='change-password'),
    path('', include(router.urls)),
]
