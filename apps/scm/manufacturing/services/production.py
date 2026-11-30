from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum, Q, Count, Max
from django.db.models.functions import TruncHour
from django.utils import timezone

from apps.scm.products.services import InventoryService, money
from apps.core.notifications.services import notify_roles
from common.events import publish
from common.sequences import next_number
from ..models import (
    BillOfMaterials, ProductionBatch, ProductionRun, ProductionScan, ProductionMismatch, Machine,
)


ZERO = Decimal('0')


SUPERVISOR_ROLES = ['supervisor']


def per_unit_rate(bom, overrides):
    """Per-unit cost from the BOM's per-unit cost lines and the batch source's overrides."""
    overrides = {k: Decimal(str(v)) for k, v in (overrides or {}).items()}
    rate = sum(overrides.values(), ZERO)
    for comp in bom.cost_components.all():
        if comp.basis == 'per_unit' and comp.type not in overrides:
            rate += comp.amount
    return rate


def per_batch_cost(bom, overrides):
    return sum(
        (c.amount for c in bom.cost_components.all()
         if c.basis == 'per_batch' and c.type not in (overrides or {})),
        ZERO,
    )


def flag_mismatch(type, details, run=None, batch=None, machine=None, operator=None, product=None,
                  expected=ZERO, actual=ZERO, reported_by=None):
    mismatch = ProductionMismatch.objects.create(
        type=type,
        run=run,
        batch=batch or (run.batch if run else None),
        machine=machine or (run.machine if run else None),
        operator=operator or (run.operator if run else None),
        product=product or (run.product if run else None),
        expected_quantity=expected,
        actual_quantity=actual,
        difference=Decimal(str(actual)) - Decimal(str(expected)),
        details=details,
        reported_by=reported_by if getattr(reported_by, 'is_authenticated', False) else None,
    )
    notify_roles(
        SUPERVISOR_ROLES,
        title=f"Production mismatch: {mismatch.get_type_display()}",
        message=details,
        category='production_mismatch',
        entity_type='manufacturing.ProductionMismatch',
        entity_id=mismatch.id,
    )
    return mismatch


def check_bom_usable(bom):
    """A product or material that was switched off can't be made / used any more."""
    if not bom.finished_product.is_active:
        raise ValueError(f"{bom.finished_product.sku} is inactive — activate it before producing it.")
    inactive = [i.raw_material.sku for i in bom.items.all() if not i.raw_material.is_active]
    if inactive:
        raise ValueError(f"Inactive materials in this recipe: {', '.join(inactive)}. Update the BOM first.")


class ProductionService:

    @staticmethod
    @transaction.atomic
    def produce(bom_id, quantity, warehouse_id, user=None, source_name='', machine_id=None,
                operator_id=None, supplier_id=None, cost_overrides=None, notes=''):
        """
        Bulk production entry (no machine scans) — supervisor only, always flagged in the mismatch log.
        1. Check raw material stock   2. Consume raw materials   3. Create batch with cost breakdown
        4. Add finished goods at batch cost (updates weighted average cost)
        """
        bom = BillOfMaterials.objects.prefetch_related('items__raw_material', 'cost_components').get(id=bom_id)
        qty = Decimal(str(quantity))
        if qty <= 0:
            raise ValueError('Quantity must be greater than zero.')
        check_bom_usable(bom)

        needs = defaultdict(Decimal)
        materials = {}
        for item in bom.items.all():
            needs[item.raw_material_id] += item.quantity_needed * qty
            materials[item.raw_material_id] = item.raw_material
        # the finished product's average cost changes: lock products, then stock rows, then take numbers
        InventoryService.lock(((p, warehouse_id) for p in [*needs, bom.finished_product_id]), products=True)
        for material_id, needed in needs.items():
            available = InventoryService.get_stock(material_id, warehouse_id)
            if available < needed:
                raise ValueError(
                    f"Not enough {materials[material_id].name}. Need: {needed}, Available: {available}"
                )

        batch = ProductionBatch.objects.create(
            batch_number=next_number('BATCH', ProductionBatch, 'batch_number'),
            bom=bom,
            finished_product=bom.finished_product,
            warehouse_id=warehouse_id,
            quantity_produced=qty,
            source_name=source_name,
            supplier_id=supplier_id,
            machine_id=machine_id,
            operator_id=operator_id,
            entry_mode='bulk',
            cost_overrides=cost_overrides or {},
            is_flagged=True,
            notes=notes,
            created_by=user,
        )

        consumed = ZERO
        for material_id, needed in needs.items():
            InventoryService.remove_stock(
                material_id, warehouse_id, needed,
                movement_type='production_out', reference=batch.batch_number, user=user,
            )
            consumed += needed * materials[material_id].cost_price
        batch.material_consumed_cost = money(consumed)
        batch.save(update_fields=['material_consumed_cost', 'updated_at'])
        batch.calculate_costs()

        InventoryService.receive_at_cost(
            bom.finished_product_id, warehouse_id, qty, batch.cost_per_unit,
            movement_type='production_in', reference=batch.batch_number, user=user,
            notes=f"Source: {source_name}" if source_name else '',
        )
        flag_mismatch(
            'no_scan_entry',
            f"{batch.batch_number}: {qty} × {bom.finished_product.name} added to stock without machine scans.",
            batch=batch, product=bom.finished_product, expected=ZERO, actual=qty, reported_by=user,
        )
        batch.refresh_from_db()
        return {
            'batch': batch,
            'produced': str(qty),
            'product': bom.finished_product.name,
            'cost_per_unit': str(batch.cost_per_unit),
            'total_cost': str(batch.total_cost),
        }

    # ── Machine runs & live scanning ──

    @staticmethod
    @transaction.atomic
    def start_run(machine_id, operator, bom_id=None, warehouse_id=None, source_name='',
                  cost_overrides=None, target_quantity=0, notes='', user=None):
        machine = Machine.objects.select_for_update().get(id=machine_id)
        if not machine.is_active:
            raise ValueError('Machine is inactive.')
        if ProductionRun.objects.filter(machine=machine, status='running').exists():
            raise ValueError(f"Machine {machine.code} already has a running production run.")
        bom_id = bom_id or machine.default_bom_id
        if not bom_id:
            raise ValueError('Choose a BOM (product recipe) for this run.')
        bom = BillOfMaterials.objects.select_related('finished_product').get(id=bom_id)
        check_bom_usable(bom)
        warehouse_id = warehouse_id or machine.warehouse_id

        batch = ProductionBatch.objects.create(
            batch_number=next_number('BATCH', ProductionBatch, 'batch_number'),
            bom=bom,
            finished_product=bom.finished_product,
            warehouse_id=warehouse_id,
            quantity_produced=0,
            source_name=source_name or machine.code,
            machine=machine,
            operator=operator,
            entry_mode='scan',
            cost_overrides=cost_overrides or {},
            notes=notes,
            created_by=user or operator,
        )
        run = ProductionRun.objects.create(
            run_number=next_number('RUN', ProductionRun, 'run_number'),
            machine=machine,
            operator=operator,
            bom=bom,
            product=bom.finished_product,
            warehouse_id=warehouse_id,
            batch=batch,
            target_quantity=target_quantity or 0,
            notes=notes,
        )
        publish('manufacturing.run_started', run=run)
        return run

    @staticmethod
    def _produce_units(run, qty, source, user, operator, code='', serial=None, approved_by=None, reason=''):
        """Consume BOM materials for `qty` units, add finished goods to stock, update batch + run counters."""
        # lock order: the batch, then products and stock rows (sorted)
        batch = ProductionBatch.objects.select_for_update().get(id=run.batch_id)
        bom_items = list(run.bom.items.select_related('raw_material'))
        InventoryService.lock(((p, run.warehouse_id) for p in [*(i.raw_material_id for i in bom_items), run.product_id]),
                              products=True)
        shortages = []
        consumed = ZERO
        for item in bom_items:
            needed = item.quantity_needed * qty
            taken = InventoryService.remove_available(
                item.raw_material_id, run.warehouse_id, needed,
                movement_type='production_out', reference=run.run_number, user=user,
            )
            consumed += taken * item.raw_material.cost_price
            if taken < needed:
                shortages.append(f"{item.raw_material.sku}: needed {needed}, stock had {taken}")

        batch.quantity_produced += qty
        batch.material_consumed_cost += money(consumed)
        batch.save(update_fields=['quantity_produced', 'material_consumed_cost', 'updated_at'])
        batch.calculate_costs()

        overrides = batch.cost_overrides or {}
        unit_cost = per_unit_rate(run.bom, overrides)
        if 'raw_material' not in overrides:
            unit_cost += consumed / qty
        InventoryService.receive_at_cost(
            run.product_id, run.warehouse_id, qty, unit_cost,
            movement_type='production_in', reference=batch.batch_number, user=user,
            notes=f"{run.machine.code} {source}",
        )

        scan = ProductionScan.objects.create(
            run=run, machine=run.machine, operator=operator, source=source,
            code=code, serial=serial or None, quantity=qty, unit_cost=unit_cost,
            approved_by=approved_by, reason=reason,
        )
        if source == 'scan':
            run.scanned_quantity += qty
        else:
            run.manual_quantity += qty
        run.last_scan_at = timezone.now()
        run.save(update_fields=['scanned_quantity', 'manual_quantity', 'last_scan_at', 'updated_at'])

        if shortages:
            flag_mismatch(
                'material_shortage',
                f"{run.run_number}: produced {qty} but raw material stock was short — " + '; '.join(shortages),
                run=run, expected=qty, actual=qty, reported_by=user,
            )
        return scan

    @staticmethod
    def _running_run(run_id=None, machine=None):
        qs = ProductionRun.objects.select_for_update(of=('self',)).select_related('machine', 'product', 'bom', 'operator')
        if run_id:
            run = qs.get(id=run_id)
        else:
            run = qs.filter(machine=machine, status='running').first()
        if not run or run.status != 'running':
            raise ValueError('No running production run for this machine.')
        return run

    @staticmethod
    @transaction.atomic
    def record_scan(code='', serial=None, run_id=None, machine=None, user=None):
        """
        One finished piece scanned off the machine → count +1 and stock +1.
        Returns {"accepted": bool, ...}; rejected scans are logged as mismatches (and committed).
        """
        run = ProductionService._running_run(run_id, machine)
        operator = user if getattr(user, 'is_authenticated', False) else run.operator
        product = run.product
        valid_codes = {c for c in (product.barcode, product.sku) if c}

        if code and code not in valid_codes:
            mismatch = flag_mismatch(
                'wrong_product',
                f"{run.run_number} on {run.machine.code}: scanned '{code}' but the run makes {product.sku}.",
                run=run, operator=operator, expected=1, actual=0, reported_by=user,
            )
            return {'accepted': False, 'reason': 'Scanned code does not match the product of this run.',
                    'mismatch_id': str(mismatch.id), 'run': run}
        if serial and ProductionScan.objects.filter(serial=serial).exists():
            mismatch = flag_mismatch(
                'duplicate_scan',
                f"{run.run_number} on {run.machine.code}: serial '{serial}' was already scanned.",
                run=run, operator=operator, expected=0, actual=1, reported_by=user,
            )
            return {'accepted': False, 'reason': 'This piece was already scanned.',
                    'mismatch_id': str(mismatch.id), 'run': run}

        scan = ProductionService._produce_units(run, Decimal('1'), 'scan', user, operator, code=code, serial=serial)
        run.refresh_from_db()
        return {'accepted': True, 'scan': scan, 'run': run}

    @staticmethod
    @transaction.atomic
    def manual_entry(run_id, quantity, reason, supervisor):
        """Operator forgot to scan: supervisor adds the pieces by hand. Always flagged."""
        qty = Decimal(str(quantity))
        if qty <= 0:
            raise ValueError('Quantity must be greater than zero.')
        if not reason:
            raise ValueError('A reason is required for manual production entry.')
        run = ProductionService._running_run(run_id)
        scan = ProductionService._produce_units(
            run, qty, 'manual', supervisor, run.operator, approved_by=supervisor, reason=reason,
        )
        ProductionBatch.objects.filter(id=run.batch_id).update(is_flagged=True)
        flag_mismatch(
            'manual_entry',
            f"{run.run_number} on {run.machine.code}: {qty} added manually by "
            f"{supervisor.full_name} — {reason}",
            run=run, expected=ZERO, actual=qty, reported_by=supervisor,
        )
        run.refresh_from_db()
        return scan, run

    @staticmethod
    @transaction.atomic
    def close_run(run_id, user, counted_quantity=None, notes=''):
        """Stop the run, add fixed per-batch costs, and compare a physical count with the scans."""
        run = ProductionService._running_run(run_id)
        batch = run.batch
        batch.calculate_costs()
        InventoryService.revalue(run.product_id, per_batch_cost(run.bom, batch.cost_overrides),
                                 reference=run.run_number)

        run.status = 'closed'
        run.ended_at = timezone.now()
        if notes:
            run.notes = f"{run.notes}\n{notes}".strip()
        if counted_quantity is not None:
            run.counted_quantity = Decimal(str(counted_quantity))
        run.save(update_fields=['status', 'ended_at', 'notes', 'counted_quantity', 'updated_at'])

        if counted_quantity is not None and run.counted_quantity != run.total_quantity:
            batch.is_flagged = True
            batch.save(update_fields=['is_flagged', 'updated_at'])
            flag_mismatch(
                'count_mismatch',
                f"{run.run_number} on {run.machine.code}: system recorded {run.total_quantity}, "
                f"physical count is {run.counted_quantity}.",
                run=run, expected=run.total_quantity, actual=run.counted_quantity, reported_by=user,
            )
        return run

    @staticmethod
    def live_dashboard(warehouse_id=None):
        """Live: which machine / operator is producing how many per minute and per hour."""
        now = timezone.now()
        today = timezone.localdate()
        scans = ProductionScan.objects.filter(created_at__date=today)
        runs = ProductionRun.objects.filter(status='running').select_related('machine', 'operator', 'product')
        if warehouse_id:
            scans = scans.filter(run__warehouse_id=warehouse_id)
            runs = runs.filter(warehouse_id=warehouse_id)

        def window(qs, minutes):
            return qs.filter(created_at__gte=now - timedelta(minutes=minutes)).aggregate(
                total=Sum('quantity'))['total'] or ZERO

        running = []
        for run in runs:
            run_scans = ProductionScan.objects.filter(run=run, source='scan')
            last_10 = window(run_scans, 10)
            last_60 = window(run_scans, 60)
            elapsed_hours = max((now - run.started_at).total_seconds() / 3600, 1 / 60)
            idle = not run.last_scan_at or (now - run.last_scan_at) > timedelta(minutes=5)
            running.append({
                'run_id': str(run.id),
                'run_number': run.run_number,
                'machine': {'id': str(run.machine_id), 'code': run.machine.code, 'name': run.machine.name},
                'operator': {'id': str(run.operator_id), 'name': run.operator.full_name},
                'product': {'id': str(run.product_id), 'sku': run.product.sku, 'name': run.product.name},
                'scanned': run.scanned_quantity,
                'manual': run.manual_quantity,
                'total': run.total_quantity,
                'target': run.target_quantity,
                'last_minute': window(run_scans, 1),
                'per_minute_10m_avg': round(last_10 / 10, 2),
                'last_hour': last_60,
                'avg_per_hour': round(float(run.scanned_quantity) / elapsed_hours, 1),
                'started_at': run.started_at,
                'last_scan_at': run.last_scan_at,
                'status': 'idle' if idle else 'producing',
            })

        by_machine = list(
            scans.values('machine_id', 'machine__code', 'machine__name').annotate(
                total=Sum('quantity'),
                scanned=Sum('quantity', filter=Q(source='scan')),
                manual=Sum('quantity', filter=Q(source='manual')),
                last_scan=Max('created_at'),
            ).order_by('machine__code')
        )
        by_operator = list(
            scans.values('operator_id', 'operator__first_name', 'operator__last_name').annotate(
                total=Sum('quantity'),
                scanned=Sum('quantity', filter=Q(source='scan')),
                manual=Sum('quantity', filter=Q(source='manual')),
            ).order_by('-total')
        )
        hourly = list(
            scans.annotate(hour=TruncHour('created_at')).values('hour')
            .annotate(total=Sum('quantity')).order_by('hour')
        )
        return {
            'as_of': now,
            'today_total': scans.aggregate(total=Sum('quantity'))['total'] or ZERO,
            'running_runs': running,
            'by_machine_today': by_machine,
            'by_operator_today': by_operator,
            'hourly_today': hourly,
            'open_mismatches': ProductionMismatch.objects.filter(is_resolved=False).aggregate(
                count=Count('id'))['count'],
        }
