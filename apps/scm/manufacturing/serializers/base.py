from rest_framework import serializers

from ..models import COST_TYPES


COST_TYPE_KEYS = [t for t, _ in COST_TYPES]


def validate_overrides(value):
    unknown = set(value) - set(COST_TYPE_KEYS)
    if unknown:
        raise serializers.ValidationError(f"Unknown cost types: {', '.join(sorted(unknown))}")
    for key, amount in value.items():
        try:
            if float(amount) < 0:
                raise ValueError
        except (TypeError, ValueError):
            raise serializers.ValidationError(f"Invalid amount for {key}.")
    return value
