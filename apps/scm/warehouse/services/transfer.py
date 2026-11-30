from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.scm.products.services import InventoryService
from common.sequences import next_number
from ..models import StockTransfer, StockTransferItem


class StockTransferService:

    @staticmethod
    @transaction.atomic
    def create(from_warehouse_id, to_warehouse_id, items, user, notes=''):
        if str(from_warehouse_id) == str(to_warehouse_id):
            raise ValueError('Source and destination warehouse must be different.')
        if not items:
            raise ValueError('At least one item is required.')
        transfer = StockTransfer.objects.create(
            transfer_number=next_number('TRF', StockTransfer, 'transfer_number'),
            from_warehouse_id=from_warehouse_id,
            to_warehouse_id=to_warehouse_id,
            notes=notes,
            created_by=user,
        )
        for item in items:
            qty = Decimal(str(item['quantity']))
            if qty <= 0:
                raise ValueError('Transfer quantity must be greater than zero.')
            StockTransferItem.objects.create(
                transfer=transfer, product_id=item['product_id'], quantity=qty,
            )
        return transfer

    @staticmethod
    @transaction.atomic
    def dispatch(transfer_id, user):
        """Take stock out of the source warehouse; it is now in transit."""
        transfer = StockTransfer.objects.select_for_update().get(id=transfer_id)
        if transfer.status != 'draft':
            raise ValueError(f"Cannot dispatch a transfer in '{transfer.status}' status.")
        InventoryService.lock((i.product_id, transfer.from_warehouse_id) for i in transfer.items.all())
        for item in transfer.items.select_related('product'):
            InventoryService.remove_stock(
                item.product_id, transfer.from_warehouse_id, item.quantity,
                movement_type='transfer_out', reference=transfer.transfer_number, user=user,
                notes=f"To {transfer.to_warehouse.code}",
            )
        transfer.status = 'in_transit'
        transfer.dispatched_by = user
        transfer.dispatched_at = timezone.now()
        transfer.save(update_fields=['status', 'dispatched_by', 'dispatched_at', 'updated_at'])
        return transfer

    @staticmethod
    @transaction.atomic
    def receive(transfer_id, user):
        """Put the stock into the destination warehouse."""
        transfer = StockTransfer.objects.select_for_update().get(id=transfer_id)
        if transfer.status != 'in_transit':
            raise ValueError(f"Cannot receive a transfer in '{transfer.status}' status.")
        InventoryService.lock((i.product_id, transfer.to_warehouse_id) for i in transfer.items.all())
        for item in transfer.items.select_related('product'):
            InventoryService.add_stock(
                item.product_id, transfer.to_warehouse_id, item.quantity,
                movement_type='transfer_in', reference=transfer.transfer_number, user=user,
                notes=f"From {transfer.from_warehouse.code}",
            )
        transfer.status = 'received'
        transfer.received_by = user
        transfer.received_at = timezone.now()
        transfer.save(update_fields=['status', 'received_by', 'received_at', 'updated_at'])
        return transfer

    @staticmethod
    @transaction.atomic
    def cancel(transfer_id, user):
        """Cancel a draft, or return in-transit stock to the source warehouse."""
        transfer = StockTransfer.objects.select_for_update().get(id=transfer_id)
        if transfer.status not in ('draft', 'in_transit'):
            raise ValueError(f"Cannot cancel a transfer in '{transfer.status}' status.")
        if transfer.status == 'in_transit':
            InventoryService.lock((i.product_id, transfer.from_warehouse_id) for i in transfer.items.all())
            for item in transfer.items.all():
                InventoryService.add_stock(
                    item.product_id, transfer.from_warehouse_id, item.quantity,
                    movement_type='transfer_in', reference=transfer.transfer_number, user=user,
                    notes='Transfer cancelled - returned to source',
                )
        transfer.status = 'cancelled'
        transfer.save(update_fields=['status', 'updated_at'])
        return transfer
