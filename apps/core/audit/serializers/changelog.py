from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import ChangeLog


class ChangeLogSerializer(ModelSerializer):
    user_name = serializers.CharField(source='user.full_name', read_only=True, default=None)
    user_email = serializers.CharField(source='user.email', read_only=True, default=None)

    class Meta:
        model = ChangeLog
        fields = ['id', 'created_at', 'entity_type', 'entity_id', 'entity_label', 'action', 'changes',
                  'user', 'user_name', 'user_email', 'path']
