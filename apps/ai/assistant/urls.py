from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('conversations', views.ConversationViewSet, basename='assistant-conversation')

urlpatterns = [
    path('status/', views.StatusView.as_view(), name='assistant-status'),
    path('chat/', views.ChatView.as_view(), name='assistant-chat'),
    path('chat/resume/', views.ResumeView.as_view(), name='assistant-resume'),
    path('', include(router.urls)),
]
