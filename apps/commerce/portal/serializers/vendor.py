from rest_framework import serializers

from apps.scm.purchases.models import Supplier
from common.serializers import ModelSerializer


class VendorPortalProfileSerializer(ModelSerializer):
    class Meta:
        model = Supplier
        fields = ['id', 'supplier_code', 'company_name', 'contact_person', 'phone', 'email', 'address']
        read_only_fields = ['id', 'supplier_code', 'company_name', 'email']


class AcknowledgeSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, default='', allow_blank=True)
