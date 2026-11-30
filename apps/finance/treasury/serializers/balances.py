from rest_framework import serializers


class CashBookQuerySerializer(serializers.Serializer):
    account = serializers.UUIDField()
    date_from = serializers.DateField()
    date_to = serializers.DateField()

    def validate(self, data):
        if data['date_from'] > data['date_to']:
            raise serializers.ValidationError('date_from must be on or before date_to.')
        return data
