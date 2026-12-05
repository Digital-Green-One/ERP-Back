from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register('conversations', views.ConversationViewSet, basename='assistant-conversation')
router.register('knowledge', views.KnowledgeViewSet, basename='assistant-knowledge')
router.register('connectors', views.ConnectorViewSet, basename='assistant-connector')

urlpatterns = [
    path('status/', views.StatusView.as_view(), name='assistant-status'),
    path('usage/', views.UsageView.as_view(), name='assistant-usage'),
    path('mcp/', views.McpView.as_view(), name='assistant-mcp'),
    path('chat/', views.ChatView.as_view(), name='assistant-chat'),
    path('chat/resume/', views.ResumeView.as_view(), name='assistant-resume'),
    path('', include(router.urls)),
]
