from rest_framework import viewsets

from common.pagination import StandardPagination
from ..models import Category
from ..serializers import CategorySerializer
from .base import CATALOG_ACCESS


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.filter(parent=None, is_active=True)
    serializer_class = CategorySerializer
    search_fields = ['name']
    pagination_class = StandardPagination
    permission_entity = 'products.categories'
    role_access = CATALOG_ACCESS

    def get_queryset(self):
        qs = Category.objects.filter(is_active=True)
        parent = self.request.query_params.get('parent')

        if parent == 'true':
            # Only top-level categories (no parent)
            qs = qs.filter(parent=None)

        elif parent == 'false':
            # Only sub-categories (has a parent)
            qs = qs.filter(parent__isnull=False)

        # If parent param not given → return ALL categories
        return qs.select_related('parent').prefetch_related('children')

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])
