from decimal import Decimal

from common.commands import OrganizationCommand
from apps.scm.products.models import Category, Product

D = Decimal

# Demo shop: paper, khata, pens and cards, bought from suppliers and resold.
# Every product is counted in pieces; bigger units are packs / cartons of pieces:
#   paper is counted in sheets — 1 ream = a pack of 500, a carton of A4 = 5 reams (2,500 sheets).
# Stock comes in through the purchase orders of seed_demo_activity; generate_barcodes adds barcodes.

CATEGORIES = ['কাগজ', 'খাতা ও কলম', 'কার্ড', 'প্লেট']

# sku, name, category, cost, wholesale, retail (per piece / sheet), pack (size, price), carton (size, price),
# reorder level (pieces)
PRODUCTS = [
    ('PLATE-150GSM', '১৫০ জিএসএম পেপার প্লেট', 'প্লেট', 3, D('3.70'), 4, (100, 370), None, 500),
    ('PAPER-OFFSET-80', 'অফসেট কাগজ ৮০ জিএসএম', 'কাগজ', D('3.30'), D('3.60'), 4, (500, 1850), None, 1000),
    ('PAPER-NEWS', 'নিউজপ্রিন্ট কাগজ', 'কাগজ', D('1.90'), D('2.10'), D('2.40'), (500, 1100), None, 1000),
    ('PAPER-A4-80', 'এ৪ কাগজ ৮০ জিএসএম', 'কাগজ', D('0.96'), D('1.08'), D('1.20'), (500, 580), (2500, 2800), 1000),
    ('KHATA-200', 'খাতা ২০০ পৃষ্ঠা', 'খাতা ও কলম', 55, 65, 80, (12, 760), None, 50),
    ('PEN-BALL', 'বলপেন', 'খাতা ও কলম', D('6.5'), 8, 10, (10, 75), None, 50),
    ('CARD-WEDDING', 'বিয়ের কার্ড', 'কার্ড', 12, 18, 25, (100, 1750), None, 50),
    ('CARD-HALKHATA', 'হালখাতার কার্ড', 'কার্ড', 4, 6, 8, (100, 580), None, 50),
]


class Command(OrganizationCommand):
    help = 'Seed categories and products: paper, khata, pens and cards of the demo shop'

    def handle(self, *args, **options):
        self.stdout.write('Seeding products...')
        categories = {}
        for name in CATEGORIES:
            categories[name], _ = Category.objects.get_or_create(name=name, defaults={'parent': None})
            self.stdout.write(f'  Category: {name}')

        for sku, name, category, cost, wholesale, retail, pack, carton, reorder in PRODUCTS:
            product, created = Product.objects.get_or_create(sku=sku, defaults={
                'name': name,
                'type': 'finished',
                'category': categories[category],
                'unit': 'pcs',
                'cost_price': cost,
                'last_cost': cost,
                'wholesale_price': wholesale,
                'retail_price': retail,
                'pack_size': pack[0] if pack else 1,
                'pack_price': pack[1] if pack else 0,
                'carton_size': carton[0] if carton else 1,
                'carton_price': carton[1] if carton else 0,
                'min_stock_level': reorder,
            })
            self.stdout.write(f"  {product.sku} - {product.name} [{'CREATED' if created else 'EXISTS'}]")

        self.stdout.write(self.style.SUCCESS('Products seeded!'))
