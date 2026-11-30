from rest_framework import serializers

from apps.finance.payments.models import Payment
from common.serializers import ModelSerializer
from ..models import Expense


class ExpenseSerializer(ModelSerializer):
    category_name = serializers.CharField(source='category.name', read_only=True)
    money_account_name = serializers.CharField(source='money_account.name', read_only=True, default=None)
    warehouse_name = serializers.CharField(source='warehouse.name', read_only=True, default=None)
    payment_number = serializers.CharField(source='payment.payment_number', read_only=True, default=None)
    po_number = serializers.CharField(source='purchase_order.po_number', read_only=True, default=None)
    created_by_name = serializers.CharField(source='created_by.full_name', read_only=True, default=None)
    voided_by_name = serializers.CharField(source='voided_by.full_name', read_only=True, default=None)

    class Meta:
        model = Expense
        fields = [
            'id', 'expense_number', 'date', 'category', 'category_name', 'amount', 'method',
            'money_account', 'money_account_name', 'warehouse', 'warehouse_name', 'purchase_order', 'po_number', 'payee', 'reference', 'notes',
            'payment', 'payment_number', 'status', 'void_reason', 'voided_at', 'voided_by', 'voided_by_name',
            'created_by', 'created_by_name', 'created_at',
        ]
        read_only_fields = fields


class ExpenseCreateSerializer(serializers.Serializer):
    category = serializers.UUIDField()
    amount = serializers.DecimalField(max_digits=15, decimal_places=2)
    method = serializers.ChoiceField(choices=Payment.METHOD_CHOICES)
    date = serializers.DateField(required=False)
    warehouse = serializers.UUIDField(required=False, allow_null=True)
    money_account = serializers.UUIDField(required=False, allow_null=True,
                                          help_text='Empty = chosen from the method and the shop')
    purchase_order = serializers.UUIDField(required=False, allow_null=True,
                                           help_text='Optional: the purchase order this cost belongs to')
    payee = serializers.CharField(required=False, default='', allow_blank=True)
    reference = serializers.CharField(required=False, default='', allow_blank=True)
    notes = serializers.CharField(required=False, default='', allow_blank=True)


class ExpenseVoidSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class ExpenseReportQuerySerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    group_by = serializers.ChoiceField(choices=['category', 'day', 'warehouse', 'payee', 'method'], default='category')
    warehouse = serializers.UUIDField(required=False)
