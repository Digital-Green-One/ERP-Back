from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction

from common.commands import OrganizationCommand
from apps.scm.products.models import Inventory, Product
from apps.scm.products.services import InventoryService
from apps.scm.warehouse.models import Warehouse

D = Decimal

# Old seed data used these type names; the model only knows finished / raw / semi.
LEGACY_TYPES = {'own_product': 'finished', 'supplier_product': 'finished', 'raw_material': 'raw'}

# Where opening stock goes (warehouse code → which product types).
# The first two are the "main stores": they keep the product's own reorder level.
MAIN_STORES = ('FACTORY-01', 'WH-MAIN')
STOCK_PLAN = {
    'FACTORY-01': ('raw', 'semi'),
    'WH-MAIN': ('raw', 'finished'),
    'SHOP-01': ('finished',),
    'WH-CTG': ('finished',),
}


def whole(value):
    """Round to whole taka."""
    return D(value).quantize(D('1'), rounding=ROUND_HALF_UP)


class Command(OrganizationCommand):
    help = (
        'Make demo data sellable: fix legacy product types, fill in missing / inconsistent prices and '
        'wholesale minimum quantities, and add opening stock where a product has none. Safe to re-run.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Show what would change, change nothing.')

    def handle(self, *args, dry_run=False, **options):
        with transaction.atomic():
            self.fix_products()
            self.add_opening_stock()
            if dry_run:
                transaction.set_rollback(True)
                self.stdout.write(self.style.WARNING('Dry run — nothing was saved.'))
            else:
                self.stdout.write(self.style.SUCCESS('Done.'))

    # ── prices ──────────────────────────────────────────────────────────────
    def fix_products(self):
        self.stdout.write('Products:')
        for p in Product.objects.order_by('sku'):
            changes = {}
            new_type = LEGACY_TYPES.get(p.type, p.type)
            if p.sku.startswith('RM-'):
                new_type = 'raw'  # raw-material SKUs, whatever type they were saved with
            if new_type != p.type:
                changes['type'] = new_type

            cost, retail, wholesale = p.cost_price, p.retail_price, p.wholesale_price
            if cost <= 0 and wholesale > 0:
                # finished goods seeded without a cost: assume a 30% margin on the wholesale price
                cost = whole(wholesale * D('0.70'))
                changes['cost_price'] = cost
            if new_type == 'raw':
                # raw materials are bought for production, not sold: no selling prices
                if changes:
                    for field, value in changes.items():
                        setattr(p, field, value)
                    p.save(update_fields=[*changes, 'updated_at'])
                continue
            if cost > 0 and (retail <= 0 or retail <= cost):
                # no selling price, or selling below cost
                retail = whole(cost * D('1.30'))
                wholesale = whole(cost * D('1.15'))
                changes.update(retail_price=retail, wholesale_price=wholesale)
            if retail > 0 and (wholesale <= 0 or wholesale > retail):
                wholesale = whole(retail * D('0.85'))
                changes['wholesale_price'] = wholesale

            # From this many pieces the wholesale price applies.
            if p.wholesale_min_qty <= 0 and wholesale > 0:
                if p.pack_size > 1:
                    min_qty = p.pack_size
                elif retail < 500:
                    min_qty = 12
                elif retail < 5000:
                    min_qty = 5
                else:
                    min_qty = 3
                changes['wholesale_min_qty'] = D(min_qty)

            # Wholesale / distributor buyers must take at least a pack (or the wholesale-price quantity).
            if p.wholesale_moq <= 0 and wholesale > 0:
                min_qty = changes.get('wholesale_min_qty', p.wholesale_min_qty)
                changes['wholesale_moq'] = D(p.pack_size) if p.pack_size > 1 else min_qty

            # Pack / carton sold at the wholesale rate when no price was set.
            if p.pack_size > 1 and p.pack_price <= 0 and wholesale > 0:
                changes['pack_price'] = whole(wholesale * p.pack_size)
            if p.carton_size > 1 and p.carton_price <= 0 and wholesale > 0:
                changes['carton_price'] = whole(wholesale * p.carton_size)

            if changes:
                for field, value in changes.items():
                    setattr(p, field, value)
                p.save(update_fields=[*changes, 'updated_at'])
                pretty = ', '.join(
                    f'{k}={v.normalize():f}' if isinstance(v, Decimal) else f'{k}={v}' for k, v in changes.items()
                )
                self.stdout.write(f'  {p.sku}: {pretty}')

    # ── stock ───────────────────────────────────────────────────────────────
    def add_opening_stock(self):
        self.stdout.write('Opening stock:')
        warehouses = {w.code: w for w in Warehouse.objects.filter(code__in=STOCK_PLAN, is_active=True)}
        missing = set(STOCK_PLAN) - set(warehouses)
        if missing:
            self.stdout.write(self.style.WARNING(f'  Skipping missing warehouses: {", ".join(sorted(missing))}'))

        for p in Product.objects.filter(is_active=True).order_by('sku'):
            for code, types in STOCK_PLAN.items():
                wh = warehouses.get(code)
                if not wh or p.type not in types:
                    continue
                if Inventory.objects.filter(product=p, warehouse=wh, quantity__gt=0).exists():
                    continue  # already has stock here — never overwrite real counts
                qty = self.opening_qty(p, code)
                if code not in MAIN_STORES:
                    # Small branch stock gets its own reorder level (a quarter of the opening stock);
                    # set before receiving so the product-wide level doesn't raise a false low-stock alert.
                    inv, _ = Inventory.objects.get_or_create(product=p, warehouse=wh, defaults={'quantity': 0})
                    if not inv.min_stock_level:
                        inv.min_stock_level = max(D(1), whole(qty / 4))
                        inv.save(update_fields=['min_stock_level', 'updated_at'])
                InventoryService.receive_at_cost(
                    p.id, wh.id, qty, p.cost_price,
                    movement_type='opening', reference='SEED-OPENING', notes='Opening stock (seed_stock)',
                )
                self.stdout.write(f'  {p.sku} @ {code}: +{qty:f} {p.unit} at cost {p.cost_price.normalize():f}')

    @staticmethod
    def opening_qty(p, code):
        """Comfortably above the reorder level so no low-stock alert fires straight away."""
        # main stores hold twice the reorder level; branches use the fixed amounts below
        reorder = (p.min_stock_level or D(0)) if code in MAIN_STORES else D(0)
        if p.type in ('raw', 'semi'):
            base = D(500) if p.unit == 'kg' else D(200)
            if code != 'FACTORY-01':
                base = base / 2
        elif p.retail_price >= 5000:   # big-ticket items: keep fewer
            base = {'WH-MAIN': D(30), 'SHOP-01': D(8), 'WH-CTG': D(10)}[code]
        else:
            base = {'WH-MAIN': D(100), 'SHOP-01': D(25), 'WH-CTG': D(40)}[code]
        return whole(max(base, reorder * 2))
