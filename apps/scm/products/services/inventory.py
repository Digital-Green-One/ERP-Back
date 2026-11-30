from decimal import Decimal

from django.db import transaction
from django.db.models import F, Q, Sum

from apps.core.notifications.services import notify_roles
from common.events import publish
from ..models import Product, Inventory, InventoryLedger, LowStockAlert


COST_PLACES = Decimal('0.0001')


class InventoryService:
    """All stock changes go through here so every change is written to the inventory ledger."""

    @staticmethod
    @transaction.atomic
    def lock(pairs, products=False):
        """
        Lock every stock row an operation with several lines will touch, all at once and always in
        the same order (product, then warehouse). Call it first, right after locking the document
        itself and before taking any document number.

        Why: locking row by row as the lines come means two sales of [A, B] and [B, A] can each hold
        one row and wait for the other (a deadlock on PostgreSQL). One sorted lock up front cannot.
        The per-line calls afterwards lock the same rows again, which is free inside one transaction.

        pairs: (product_id, warehouse_id) for every line. products=True also locks the products
        first, for operations that change the average cost (receiving at cost, returns to supplier).
        See docs/ARCHITECTURE.md, "Lock order".
        """
        pairs = sorted({(str(p), str(w)) for p, w in pairs})
        if not pairs:
            return
        known = Product.objects.filter(id__in={p for p, _ in pairs}).order_by('id')
        if products:
            known = known.select_for_update()
        # an unknown product is left alone here: the caller's own checks report it properly
        known = {str(i) for i in known.values_list('id', flat=True)}
        pairs = [(p, w) for p, w in pairs if p in known]
        if not pairs:
            return
        for product_id, warehouse_id in pairs:
            Inventory.objects.get_or_create(product_id=product_id, warehouse_id=warehouse_id,
                                            defaults={'quantity': 0})
        rows = Q()
        for product_id, warehouse_id in pairs:
            rows |= Q(product_id=product_id, warehouse_id=warehouse_id)
        list(Inventory.objects.select_for_update().filter(rows)
             .order_by('product_id', 'warehouse_id').values_list('id', flat=True))

    @staticmethod
    def _locked_inventory(product_id, warehouse_id):
        inv, _ = Inventory.objects.select_for_update().get_or_create(
            product_id=product_id,
            warehouse_id=warehouse_id,
            defaults={'quantity': 0},
        )
        return inv

    @staticmethod
    def _record(inv, movement_type, quantity, unit_cost, reference, user, notes):
        avg_cost = Product.objects.filter(id=inv.product_id).values_list('cost_price', flat=True).first()
        entry = InventoryLedger.objects.create(
            avg_cost_after=avg_cost,
            product_id=inv.product_id,
            warehouse_id=inv.warehouse_id,
            movement_type=movement_type,
            quantity=quantity,
            balance_after=inv.quantity,
            unit_cost=unit_cost if unit_cost is not None else inv.product.cost_price,
            reference=str(reference)[:100],
            notes=str(notes)[:300],
            created_by=user if getattr(user, 'is_authenticated', False) else None,
        )
        publish('products.stock_moved', entry=entry)

    @staticmethod
    @transaction.atomic
    def add_stock(product_id, warehouse_id, quantity, movement_type='adjustment',
                  reference='', user=None, unit_cost=None, notes=''):
        qty = Decimal(str(quantity))
        if qty <= 0:
            raise ValueError('Quantity must be greater than zero.')
        inv = InventoryService._locked_inventory(product_id, warehouse_id)
        inv.quantity = F('quantity') + qty
        inv.save(update_fields=['quantity', 'updated_at'])
        inv.refresh_from_db()

        InventoryService._record(inv, movement_type, qty, unit_cost, reference, user, notes)
        InventoryService._check_low_stock(inv)
        return inv

    @staticmethod
    @transaction.atomic
    def remove_stock(product_id, warehouse_id, quantity, movement_type='adjustment',
                     reference='', user=None, unit_cost=None, notes=''):
        qty = Decimal(str(quantity))
        if qty <= 0:
            raise ValueError('Quantity must be greater than zero.')
        inv = InventoryService._locked_inventory(product_id, warehouse_id)
        if inv.quantity < qty:
            raise ValueError(
                f"Not enough stock for {inv.product.sku}. "
                f"Available: {inv.quantity}, Needed: {qty}"
            )
        inv.quantity = F('quantity') - qty
        inv.save(update_fields=['quantity', 'updated_at'])
        inv.refresh_from_db()

        InventoryService._record(inv, movement_type, -qty, unit_cost, reference, user, notes)
        InventoryService._check_low_stock(inv)
        return inv

    @staticmethod
    @transaction.atomic
    def remove_available(product_id, warehouse_id, quantity, **kwargs):
        """Remove up to `quantity`; returns how much was actually removed (used by machine scans)."""
        inv = InventoryService._locked_inventory(product_id, warehouse_id)
        take = min(Decimal(str(quantity)), max(inv.quantity, Decimal('0')))
        if take > 0:
            InventoryService.remove_stock(product_id, warehouse_id, take, **kwargs)
        return take

    @staticmethod
    @transaction.atomic
    def receive_at_cost(product_id, warehouse_id, quantity, unit_cost,
                        movement_type, reference='', user=None, notes=''):
        """
        Add stock that arrives at a known cost and update the product's weighted average cost:

            new average = (old qty × old average + new qty × new cost) / (old qty + new qty)

        Example: 100 pcs @ 2.00 in stock, batch of 50 pcs @ 2.60 arrives
                 → (100×2.00 + 50×2.60) / 150 = 2.20
        """
        qty = Decimal(str(quantity))
        cost = Decimal(str(unit_cost))
        product = Product.objects.select_for_update().get(id=product_id)
        old_qty = Inventory.objects.filter(product_id=product_id).aggregate(
            total=Sum('quantity')
        )['total'] or Decimal('0')
        old_qty = max(old_qty, Decimal('0'))

        if old_qty + qty > 0:
            product.cost_price = (
                (old_qty * product.cost_price + qty * cost) / (old_qty + qty)
            ).quantize(COST_PLACES)
        product.last_cost = cost.quantize(COST_PLACES)
        product.save(update_fields=['cost_price', 'last_cost', 'updated_at'])

        return InventoryService.add_stock(
            product_id, warehouse_id, qty, movement_type=movement_type,
            reference=reference, user=user, unit_cost=cost, notes=notes,
        )

    @staticmethod
    @transaction.atomic
    def remove_at_cost(product_id, warehouse_id, quantity, unit_cost,
                       movement_type, reference='', user=None, notes=''):
        """
        Take out stock that leaves at a known cost (goods sent back to the supplier) and take that
        value out of the weighted average cost, the reverse of receive_at_cost:

            new average = (qty × average - returned qty × its cost) / (qty - returned qty)

        Example: 100 @ 30 + 100 @ 40 → average 35; return the 100 @ 40 → 100 left at 30
        """
        qty = Decimal(str(quantity))
        cost = Decimal(str(unit_cost))
        product = Product.objects.select_for_update().get(id=product_id)
        on_hand = Inventory.objects.filter(product_id=product_id).aggregate(
            total=Sum('quantity')
        )['total'] or Decimal('0')
        left = on_hand - qty
        if left > 0:
            value_left = on_hand * product.cost_price - qty * cost
            # never let a return push the average below zero
            product.cost_price = max(value_left / left, Decimal('0')).quantize(COST_PLACES)
            product.save(update_fields=['cost_price', 'updated_at'])
        # (if there isn't enough stock this raises and the whole change is rolled back)
        inv = InventoryService.remove_stock(
            product_id, warehouse_id, qty, movement_type=movement_type,
            reference=reference, user=user, unit_cost=cost, notes=notes,
        )
        return inv

    @staticmethod
    @transaction.atomic
    def revalue(product_id, extra_cost, reference=''):
        """Spread an extra cost (e.g. fixed per-batch machine/overhead) over the stock on hand."""
        extra_cost = Decimal(str(extra_cost))
        if extra_cost == 0:
            return
        product = Product.objects.select_for_update().get(id=product_id)
        on_hand = Inventory.objects.filter(product_id=product_id).aggregate(total=Sum('quantity'))['total'] or 0
        if on_hand > 0:
            product.cost_price = (product.cost_price + extra_cost / on_hand).quantize(COST_PLACES)
            product.save(update_fields=['cost_price', 'updated_at'])
            publish('products.revalued', product_id=product_id, amount=extra_cost, reference=reference)

    @staticmethod
    @transaction.atomic
    def set_quantity(product_id, warehouse_id, new_quantity, reference='', user=None, notes=''):
        """Stock count: bring system quantity to the counted quantity. Returns the difference."""
        inv = InventoryService._locked_inventory(product_id, warehouse_id)
        diff = Decimal(str(new_quantity)) - inv.quantity
        if diff > 0:
            InventoryService.add_stock(product_id, warehouse_id, diff, 'adjustment', reference, user, notes=notes)
        elif diff < 0:
            InventoryService.remove_stock(product_id, warehouse_id, -diff, 'adjustment', reference, user, notes=notes)
        return diff

    @staticmethod
    def get_stock(product_id, warehouse_id):
        try:
            return Inventory.objects.get(product_id=product_id, warehouse_id=warehouse_id).quantity
        except Inventory.DoesNotExist:
            return Decimal('0')

    @staticmethod
    def _check_low_stock(inventory):
        """Raise (and notify) a low-stock alert, or auto-resolve it once stock is back up."""
        threshold = inventory.min_stock_level or inventory.product.min_stock_level
        open_alerts = LowStockAlert.objects.filter(
            product_id=inventory.product_id,
            warehouse_id=inventory.warehouse_id,
            is_resolved=False,
        )
        if threshold > 0 and inventory.quantity <= threshold:
            alert = open_alerts.first()
            if alert:
                alert.current_quantity = inventory.quantity
                alert.save(update_fields=['current_quantity', 'updated_at'])
                return
            alert = LowStockAlert.objects.create(
                product_id=inventory.product_id,
                warehouse_id=inventory.warehouse_id,
                current_quantity=inventory.quantity,
                threshold=threshold,
            )
            notify_roles(
                ['warehouse', 'purchase'],
                title=f"Low stock: {inventory.product.name}",
                message=(
                    f"{inventory.product.sku} at {inventory.warehouse.code} is down to "
                    f"{inventory.quantity} (alert level {threshold})."
                ),
                category='low_stock',
                entity_type='products.LowStockAlert',
                entity_id=alert.id,
            )
        else:
            open_alerts.update(is_resolved=True, current_quantity=inventory.quantity)


class LowStockAlertManager:
    """Manages low stock alerts."""

    @staticmethod
    def get_active_alerts():
        return LowStockAlert.objects.filter(is_resolved=False).select_related('product', 'warehouse')

    @staticmethod
    def resolve_alert(alert_id):
        alert = LowStockAlert.objects.get(id=alert_id)
        alert.is_resolved = True
        alert.save(update_fields=['is_resolved'])
        return alert
