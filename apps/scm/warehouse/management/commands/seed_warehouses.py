from common.commands import OrganizationCommand
from apps.scm.warehouse.models import Warehouse

# The demo shop sells from one place: its shop in Puraton Bazar.
WAREHOUSES = [
    {'code': 'SHOP-01', 'name': 'পুরাতন বাজার দোকান', 'address': 'পুরাতন বাজার, উল্লাপাড়া, সিরাজগঞ্জ'},
]


class Command(OrganizationCommand):
    help = 'Seed warehouses'

    def handle(self, *args, **options):
        self.stdout.write('Seeding warehouses...')
        for data in WAREHOUSES:
            obj, created = Warehouse.objects.get_or_create(
                code=data['code'], defaults={'name': data['name'], 'address': data['address']},
            )
            self.stdout.write(f"  Warehouse: {obj.code} - {obj.name} [{'CREATED' if created else 'EXISTS'}]")
        self.stdout.write(self.style.SUCCESS('Warehouses seeded!'))
