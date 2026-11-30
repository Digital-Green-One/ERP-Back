from rest_framework import serializers

from common.permissions import has_perm
from common.serializers import ModelSerializer
from ..models import Machine


class MachineSerializer(ModelSerializer):
    api_key = serializers.SerializerMethodField()
    running_run = serializers.SerializerMethodField()

    class Meta:
        model = Machine
        fields = ['id', 'code', 'name', 'warehouse', 'default_bom', 'location', 'is_active',
                  'api_key', 'running_run', 'created_at']
        read_only_fields = ['id', 'created_at']

    def get_api_key(self, obj):
        request = self.context.get('request')
        if request and has_perm(request.user, 'manufacturing.machines.api_key'):
            return obj.api_key
        return None

    def get_running_run(self, obj):
        run = obj.runs.filter(status='running').first()
        return {'id': str(run.id), 'run_number': run.run_number, 'total': run.total_quantity} if run else None
