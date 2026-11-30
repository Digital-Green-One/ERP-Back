from collections import defaultdict

from django.db import transaction

from common.commands import OrganizationCommand
from apps.scm.products.barcodes import BARCODE_FIELDS, fill_missing_barcodes, generate_unique_code
from apps.scm.products.models import Product


class Command(OrganizationCommand):
    help = (
        'Give every product a piece barcode (and pack / carton barcodes where it is sold that way). '
        'With --fix-duplicates, a code shared by several products stays with the oldest one and the '
        'others get a new code. Safe to re-run.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--fix-duplicates', action='store_true')
        parser.add_argument('--dry-run', action='store_true', help='Show what would change, change nothing.')

    def handle(self, *args, fix_duplicates=False, dry_run=False, **options):
        with transaction.atomic():
            if fix_duplicates:
                self.fix_duplicates()
            for product in Product.objects.order_by('sku'):
                generated = fill_missing_barcodes(product)
                if generated:
                    product.save(update_fields=[*generated, 'updated_at'])
                    shown = ', '.join(f'{f}={getattr(product, f)}' for f in generated)
                    self.stdout.write(f'  {product.sku}: {shown}')
            if dry_run:
                transaction.set_rollback(True)
                self.stdout.write(self.style.WARNING('Dry run — nothing was saved.'))
            else:
                self.stdout.write(self.style.SUCCESS('Done.'))

    def fix_duplicates(self):
        owners = defaultdict(list)   # code → [(product, field)], oldest product first
        for product in Product.objects.order_by('created_at'):
            for field in BARCODE_FIELDS:
                code = getattr(product, field)
                if code:
                    owners[code].append((product, field))
        for code, uses in owners.items():
            for product, field in uses[1:]:
                new = generate_unique_code(Product, product.pk)
                setattr(product, field, new)
                product.save(update_fields=[field, 'updated_at'])
                self.stdout.write(
                    f'  duplicate {code}: {product.sku}.{field} → {new} (kept on {uses[0][0].sku})'
                )
