from common.commands import OrganizationCommand
from apps.scm.purchases.models import Supplier

# Who the demo shop buys from: paper, khata and pens, and the printed cards.
SUPPLIERS = [
    {'supplier_code': 'SUP-001', 'company_name': 'মেঘনা পেপার সাপ্লাই', 'contact_person': 'মোঃ আনোয়ার হোসেন',
     'phone': '01711000101', 'address': 'বাংলাবাজার, ঢাকা'},
    {'supplier_code': 'SUP-002', 'company_name': 'রূপালী ষ্টেশনারী হোলসেল', 'contact_person': 'মোঃ কামরুল ইসলাম',
     'phone': '01711000102', 'address': 'এস এস রোড, সিরাজগঞ্জ'},
    {'supplier_code': 'SUP-003', 'company_name': 'নিউ প্রিন্টিং প্রেস', 'contact_person': 'মোঃ সাইফুল ইসলাম',
     'phone': '01711000103', 'address': 'বাসস্ট্যান্ড, উল্লাপাড়া'},
]


class Command(OrganizationCommand):
    help = 'Seed suppliers: paper, stationery and the card printer'

    def handle(self, *args, **options):
        self.stdout.write('Seeding suppliers...')
        for data in SUPPLIERS:
            obj, created = Supplier.objects.get_or_create(supplier_code=data['supplier_code'], defaults=data)
            self.stdout.write(f"  {obj.supplier_code} {obj.company_name} [{'CREATED' if created else 'EXISTS'}]")
        self.stdout.write(self.style.SUCCESS('Suppliers seeded!'))
