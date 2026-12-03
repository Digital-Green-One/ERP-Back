from rest_framework import serializers


class ChatSerializer(serializers.Serializer):
    message = serializers.CharField(min_length=1, max_length=4000)
    conversation_id = serializers.UUIDField(required=False, allow_null=True, help_text='Empty = a new conversation')


class DocumentSerializer(serializers.Serializer):
    title = serializers.CharField(min_length=1, max_length=200)
    text = serializers.CharField(min_length=1, max_length=200_000)


class ResumeSerializer(serializers.Serializer):
    conversation_id = serializers.UUIDField()
    approved = serializers.BooleanField()
