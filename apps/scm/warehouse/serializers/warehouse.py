from common.serializers import ModelSerializer
from ..models import Warehouse


class WarehouseSerializer(ModelSerializer):
    class Meta:
        model = Warehouse
        fields = '__all__'
