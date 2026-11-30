from common.serializers import ModelSerializer
from ..models import Notification


class NotificationSerializer(ModelSerializer):
    class Meta:
        model = Notification
        fields = ['id', 'category', 'title', 'message', 'entity_type', 'entity_id', 'is_read', 'read_at', 'created_at']
        read_only_fields = fields
