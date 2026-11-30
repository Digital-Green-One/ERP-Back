from common.commands import OrganizationCommand
from apps.commerce.sales.models import Customer

# Who buys: shops, a library and a school (wholesale), and a few retail customers.
# Credit limit 0 = no limit.
CUSTOMERS = [
    {'customer_code': 'CUS-001', 'name': 'আহ্‌মাদ ষ্টোর', 'phone': '01712000201',
     'address': 'বাজার রোড, উল্লাপাড়া', 'type': 'wholesale'},
    {'customer_code': 'CUS-002', 'name': 'রহিম লাইব্রেরী', 'phone': '01712000202',
     'address': 'স্টেশন রোড, উল্লাপাড়া', 'type': 'wholesale'},
    {'customer_code': 'CUS-003', 'name': 'উল্লাপাড়া মডেল স্কুল', 'phone': '01712000203',
     'address': 'উল্লাপাড়া, সিরাজগঞ্জ', 'type': 'wholesale'},
    {'customer_code': 'CUS-004', 'name': 'করিম ষ্টেশনারী', 'phone': '01712000204',
     'address': 'সলপ বাজার, উল্লাপাড়া', 'type': 'retail'},
    {'customer_code': 'CUS-005', 'name': 'মোঃ জসিম উদ্দিন', 'phone': '01712000205',
     'address': 'পুরাতন বাজার, উল্লাপাড়া', 'type': 'retail'},
]


class Command(OrganizationCommand):
    help = 'Seed customers: shops, a library, a school and retail customers'

    def handle(self, *args, **options):
        self.stdout.write('Seeding customers...')
        for data in CUSTOMERS:
            obj, created = Customer.objects.get_or_create(
                customer_code=data['customer_code'],
                defaults={k: v for k, v in data.items() if k != 'customer_code'},
            )
            self.stdout.write(f"  [{obj.type.upper()}] {obj.name} [{'CREATED' if created else 'EXISTS'}]")
        self.stdout.write(self.style.SUCCESS('Customers seeded!'))
