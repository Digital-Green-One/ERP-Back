from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.finance.payments.services import PaymentService
from apps.scm.products.models import Product
from apps.scm.products.services import InventoryService
from common.sequences import next_number
from ..models import (
    PurchaseOrder, PurchaseOrderItem, Supplier, GoodsReceipt, GoodsReceiptItem, PurchaseReturn,
    PurchaseReturnItem,
)


class PurchaseService:

    @staticmethod
    def _write_items(po, items_data):
        if not items_data:
            raise ValueError('A purchase order needs at least one item.')
        total = Decimal('0')
        seen = set()
        for item_data in items_data:
            product = Product.objects.get(id=item_data['product_id'])
            qty = Decimal(str(item_data['quantity']))
            cost = Decimal(str(item_data['unit_cost']))
            if qty <= 0:
                raise ValueError(f"Quantity for {product.sku} must be greater than zero.")
            # a ৳0 cost would drag the product's weighted average cost down
            if cost <= 0:
                raise ValueError(f"Unit cost for {product.sku} must be greater than zero.")
            if not product.is_active:
                raise ValueError(f"{product.sku} is inactive.")
            if product.id in seen:
                raise ValueError(f"{product.sku} is listed twice — put the total quantity on one line.")
            seen.add(product.id)
            item = PurchaseOrderItem.objects.create(
                purchase_order=po, product=product, quantity=qty, unit_cost=cost,
            )
            total += item.total
        po.total_amount = total
        po.save(update_fields=['total_amount', 'updated_at'])
        po.update_payment()

    @staticmethod
    @transaction.atomic
    def create_order(supplier_id, warehouse_id, items_data, user, notes='', expected_date=None):
        """Create PO with items and calculate total."""
        supplier = Supplier.objects.get(id=supplier_id)
        if not supplier.is_active:
            raise ValueError('Supplier is inactive.')
        po = PurchaseOrder.objects.create(
            po_number=next_number('PO', PurchaseOrder, 'po_number'),
            supplier=supplier,
            warehouse_id=warehouse_id,
            notes=notes,
            expected_date=expected_date,
            created_by=user,
        )
        PurchaseService._write_items(po, items_data)
        return po

    @staticmethod
    @transaction.atomic
    def update_order(po_id, items_data=None, **fields):
        """Only draft POs can be edited. `items_data` replaces all items."""
        po = PurchaseOrder.objects.select_for_update().get(id=po_id)
        if po.status != 'draft':
            raise ValueError('Only draft purchase orders can be edited.')
        if fields.get('supplier_id') and not Supplier.objects.filter(id=fields['supplier_id'], is_active=True).exists():
            raise ValueError('Supplier is inactive.')
        for name in ('supplier_id', 'warehouse_id', 'notes', 'expected_date'):
            if name in fields:
                setattr(po, name, fields[name])
        po.save()
        if items_data is not None:
            po.items.all().delete()
            PurchaseService._write_items(po, items_data)
        return po

    @staticmethod
    @transaction.atomic
    def approve(po_id, user=None):
        po = PurchaseOrder.objects.select_for_update().get(id=po_id)
        if po.status != 'draft':
            raise ValueError('Only draft PO can be approved')
        if not po.items.exists():
            raise ValueError('Cannot approve an empty purchase order.')
        po.status = 'ordered'
        po.save(update_fields=['status', 'updated_at'])
        return po

    @staticmethod
    @transaction.atomic
    def cancel(po_id, user=None):
        po = PurchaseOrder.objects.select_for_update().get(id=po_id)
        if po.status not in ('draft', 'ordered'):
            raise ValueError(f"Cannot cancel a PO in '{po.status}' status. Use a purchase return instead.")
        if po.amount_paid > 0:
            raise ValueError('This PO has payments. Record a supplier refund before cancelling.')
        po.status = 'cancelled'
        po.cancelled_at = timezone.now()
        po.save(update_fields=['status', 'cancelled_at', 'updated_at'])
        po.update_payment()
        return po

    @staticmethod
    @transaction.atomic
    def receive_goods(po_id, user, items=None, notes=''):
        """
        Receive all pending items, or only some: items=[{"item_id", "quantity"}].
        Adds stock and updates each product's weighted average cost.
        """
        po = PurchaseOrder.objects.select_for_update().get(id=po_id)
        if po.status not in ('ordered', 'partially_received'):
            raise ValueError(f"Cannot receive PO in '{po.status}' status")

        po_items = {str(i.id): i for i in po.items.select_related('product')}
        if items:
            lines = []
            for line in items:
                item = po_items.get(str(line['item_id']))
                if item is None:
                    raise ValueError(f"Item {line['item_id']} is not on this purchase order.")
                lines.append((item, Decimal(str(line['quantity']))))
        else:
            lines = [(i, i.pending_quantity) for i in po_items.values() if i.pending_quantity > 0]
        if not lines:
            raise ValueError('Nothing left to receive on this purchase order.')

        # receiving changes average costs: lock the products, then the stock rows, then take the number
        InventoryService.lock(((item.product_id, po.warehouse_id) for item, _ in lines), products=True)
        grn = GoodsReceipt.objects.create(
            grn_number=next_number('GRN', GoodsReceipt, 'grn_number'),
            purchase_order=po,
            warehouse=po.warehouse,
            notes=notes,
            received_by=user,
        )
        for item, qty in lines:
            if qty <= 0:
                raise ValueError('Received quantity must be greater than zero.')
            if qty > item.pending_quantity:
                raise ValueError(
                    f"Cannot receive {qty} of {item.product.sku}; only {item.pending_quantity} pending."
                )
            InventoryService.receive_at_cost(
                item.product_id, po.warehouse_id, qty, item.unit_cost,
                movement_type='purchase', reference=grn.grn_number, user=user,
                notes=f"{po.po_number} / {po.supplier.company_name}",
            )
            GoodsReceiptItem.objects.create(
                receipt=grn, po_item=item, product=item.product, quantity=qty, unit_cost=item.unit_cost,
            )
            item.received_quantity += qty
            item.save(update_fields=['received_quantity', 'updated_at'])

        fully = all(i.received_quantity >= i.quantity for i in po.items.all())
        po.status = 'received' if fully else 'partially_received'
        po.save(update_fields=['status', 'updated_at'])
        return po, grn

    @staticmethod
    @transaction.atomic
    def create_return(po_id, items, user, reason=''):
        """Send received goods back to the supplier: items=[{"item_id", "quantity"}]."""
        po = PurchaseOrder.objects.select_for_update().get(id=po_id)
        if po.status not in ('partially_received', 'received'):
            raise ValueError('Only received goods can be returned.')
        if not items:
            raise ValueError('At least one item is required.')
        po_items = {str(i.id): i for i in po.items.select_related('product')}
        InventoryService.lock(((po_items[str(l['item_id'])].product_id, po.warehouse_id)
                               for l in items if str(l['item_id']) in po_items), products=True)

        ret = PurchaseReturn.objects.create(
            return_number=next_number('PRN', PurchaseReturn, 'return_number'),
            purchase_order=po,
            warehouse=po.warehouse,
            reason=reason,
            created_by=user,
        )
        total = Decimal('0')
        for line in items:
            item = po_items.get(str(line['item_id']))
            if item is None:
                raise ValueError(f"Item {line['item_id']} is not on this purchase order.")
            qty = Decimal(str(line['quantity']))
            returnable = item.received_quantity - item.returned_quantity
            if qty <= 0 or qty > returnable:
                raise ValueError(f"Can return at most {returnable} of {item.product.sku}.")
            InventoryService.remove_at_cost(
                item.product_id, po.warehouse_id, qty, item.unit_cost,
                movement_type='purchase_return', reference=ret.return_number, user=user, notes=reason,
            )
            line_total = qty * item.unit_cost
            PurchaseReturnItem.objects.create(
                purchase_return=ret, po_item=item, product=item.product,
                quantity=qty, unit_cost=item.unit_cost, total=line_total,
            )
            item.returned_quantity += qty
            item.save(update_fields=['returned_quantity', 'updated_at'])
            total += line_total

        ret.total_amount = total
        ret.save(update_fields=['total_amount', 'updated_at'])
        po.return_amount += total
        po.save(update_fields=['return_amount', 'updated_at'])
        po.update_payment()
        return ret

    @staticmethod
    @transaction.atomic
    def make_payment(po_id, amount, method, user, reference='', notes=''):
        """Record payment for a purchase order."""
        po = PurchaseOrder.objects.select_for_update().get(id=po_id)
        amount = Decimal(str(amount))
        if po.status == 'cancelled':
            raise ValueError('Cannot pay a cancelled purchase order.')
        if amount <= 0:
            raise ValueError('Payment amount must be greater than zero.')
        if amount > po.balance:
            raise ValueError(f"Payment {amount} is more than the balance due ({po.balance}).")
        payment = PaymentService.create(
            'pay_to_supplier', amount, method, user,
            purchase_order=po, reference=reference, notes=notes,
        )
        po.update_payment()
        return payment

    @staticmethod
    @transaction.atomic
    def receive_refund(po_id, amount, method, user, reference='', notes=''):
        """Money back from the supplier when we paid more than we owe (e.g. after a return)."""
        po = PurchaseOrder.objects.select_for_update().get(id=po_id)
        amount = Decimal(str(amount))
        owed_to_us = -po.balance
        if amount <= 0 or amount > owed_to_us:
            raise ValueError(f"Refund must be between 0 and {max(owed_to_us, 0)}.")
        payment = PaymentService.create(
            'refund_from_supplier', amount, method, user,
            purchase_order=po, source='return', reference=reference, notes=notes,
        )
        po.update_payment()
        return payment
