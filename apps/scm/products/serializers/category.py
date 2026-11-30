from rest_framework import serializers
from common.serializers import ModelSerializer

from ..models import Category


class CategorySerializer(ModelSerializer):
    children = serializers.SerializerMethodField()
    parent_name = serializers.CharField(
        source='parent.name', read_only=True, default=None
    )
    product_count = serializers.SerializerMethodField()

    class Meta:
        model = Category
        fields = [
            'id', 'name', 'parent', 'parent_name',
            'children', 'product_count', 'is_active',
        ]

    def get_children(self, obj):
        # Only show children if this is a top-level category
        children = obj.children.filter(is_active=True)
        if children.exists():
            return CategorySerializer(children, many=True).data
        return []

    def get_product_count(self, obj):
        return obj.products.filter(is_active=True).count()
