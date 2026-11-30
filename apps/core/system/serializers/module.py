from rest_framework import serializers


class ModuleUpdateSerializer(serializers.Serializer):
    enabled = serializers.BooleanField()


class FeatureUpdateSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(required=False, allow_null=True)
    config = serializers.DictField(required=False)
    reset = serializers.BooleanField(required=False, default=False,
                                     help_text='true = forget all changes and go back to the defaults')
