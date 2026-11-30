from rest_framework import viewsets

from common.permissions import ANY_EMPLOYEE
from ..models import ExpenseCategory
from ..serializers import ExpenseCategorySerializer


class ExpenseCategoryViewSet(viewsets.ModelViewSet):
    """Delete = retire (is_active false): categories with expenses stay for the history."""
    queryset = ExpenseCategory.objects.all()
    serializer_class = ExpenseCategorySerializer
    filterset_fields = ['is_active']
    search_fields = ['name']
    permission_entity = 'expenses.categories'
    role_access = {'read': [ANY_EMPLOYEE], 'write': ['accountant']}

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=['is_active', 'updated_at'])
