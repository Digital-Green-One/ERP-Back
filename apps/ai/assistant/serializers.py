from rest_framework import serializers


class ChatSerializer(serializers.Serializer):
    message = serializers.CharField(min_length=1, max_length=4000)
    conversation_id = serializers.UUIDField(required=False, allow_null=True, help_text='Empty = a new conversation')


class DocumentSerializer(serializers.Serializer):
    title = serializers.CharField(min_length=1, max_length=200)
    text = serializers.CharField(min_length=1, max_length=200_000)


class ConnectorSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=24, required=False)
    url = serializers.CharField(max_length=500, required=False)
    token_env = serializers.CharField(max_length=80, required=False, allow_blank=True)
    is_active = serializers.BooleanField(required=False)


class ConnectorToolsSerializer(serializers.Serializer):
    modes = serializers.DictField(child=serializers.ChoiceField(choices=['off', 'ask', 'read']))


class ResumeSerializer(serializers.Serializer):
    conversation_id = serializers.UUIDField()
    approved = serializers.BooleanField()
