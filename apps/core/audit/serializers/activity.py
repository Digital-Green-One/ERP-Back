from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import AuditLog


class AuditLogSerializer(ModelSerializer):
    user_email = serializers.CharField(source='user.email', read_only=True, default=None)
    user_name = serializers.CharField(source='user.full_name', read_only=True, default=None)

    class Meta:
        model = AuditLog
        fields = [
            'id', 'user', 'user_email', 'user_name', 'user_type',
            'action', 'entity_type', 'entity_id', 'old_values', 'new_values', 'response_data',
            'method', 'path', 'status_code', 'ip_address', 'user_agent', 'created_at',
        ]
