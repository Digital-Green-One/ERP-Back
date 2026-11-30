from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.scm.products.models import Product
from apps.scm.products.services import InventoryService, money
from common.sequences import next_number
from ..models import StockAdjustment, StockAdjustmentItem


class StockAdjustmentService:

    @staticmethod
    @transaction.atomic
    def create(warehouse_id, reason, items, user, notes='', adjusted_at=None):
        """
        items: [{"product_id", "counted_quantity"}]  → set stock to the counted figure
           or  [{"product_id", "quantity_change"}]   → add (+) or remove (-) stock
        """
        if not items:
            raise ValueError('At least one item is required.')
        adjusted_at = adjusted_at or timezone.now()
        if adjusted_at > timezone.now() + timedelta(minutes=5):
            raise ValueError('The date and time cannot be in the future.')
        InventoryService.lock((item['product_id'], warehouse_id) for item in items)
        adjustment = StockAdjustment.objects.create(
            adjustment_number=next_number('ADJ', StockAdjustment, 'adjustment_number'),
            adjusted_at=adjusted_at,
            warehouse_id=warehouse_id,
            reason=reason,
            notes=notes,
            created_by=user,
        )
        for item in items:
            product = Product.objects.get(id=item['product_id'])
            current = InventoryService.get_stock(product.id, warehouse_id)
            if item.get('counted_quantity') is not None:
                new_qty = Decimal(str(item['counted_quantity']))
            elif item.get('quantity_change') is not None:
                new_qty = current + Decimal(str(item['quantity_change']))
            else:
                raise ValueError('Each item needs counted_quantity or quantity_change.')
            if new_qty < 0:
                raise ValueError(f"Stock of {product.sku} cannot go below zero (current {current}).")

            diff = InventoryService.set_quantity(
                product.id, warehouse_id, new_qty,
                reference=adjustment.adjustment_number, user=user,
                notes=item.get('note') or adjustment.get_reason_display(),
            )
            StockAdjustmentItem.objects.create(
                adjustment=adjustment,
                product=product,
                system_quantity=current,
                new_quantity=new_qty,
                difference=diff,
                unit_cost=product.cost_price,
                value_difference=money(diff * product.cost_price),
            )
        return adjustment
