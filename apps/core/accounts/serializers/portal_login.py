from rest_framework import serializers


class PortalLoginSerializer(serializers.Serializer):
    """Create a login for a customer or vendor record."""
    email = serializers.EmailField(required=False)
    password = serializers.CharField(write_only=True, min_length=8)
