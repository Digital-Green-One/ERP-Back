from common.commands import OrganizationCommand
from common.tenancy import current_organization

# The demo shop: a paper and stationery shop in Ullapara, with its printed cash memo (ক্যাশ মেমো).
COMPANY = {
    'name': 'শহিদ পেপার হাউজ এন্ড ষ্টেশনারী',
    'legal_name': 'শহিদ পেপার হাউজ এন্ড ষ্টেশনারী',
    'phone': '01711-412435',
    'address': 'পুরাতন বাজার, উল্লাপাড়া, সিরাজগঞ্জ',
}
MEMO = {
    'shop_name': 'শহিদ পেপার হাউজ এন্ড ষ্টেশনারী',
    'top_line': 'বিসমিল্লাহির রাহমানির রাহিম',
    'title': 'ক্যাশ মেমো',
    'proprietor': 'প্রোঃ মোঃ শহিদুল ইসলাম ও মোঃ শাহাদৎ হোসেন',
    'phones': '০১৭১১-৪১২৪৩৫, ০১৭০০-৮৫১৭১২',
    'tagline': 'এখানে সর্ব প্রকার স্কুল-কলেজের কাগজ, খাতাপত্র, কলম, অফিস ষ্টেশনারী, বিয়ের কার্ড, '
               'হালখাতার কার্ড সুলভ মূল্যে বিক্রয় করা হয়।',
    'footer_note': 'বিক্রিত মাল ফেরত লওয়া হয় না।',
    'language': 'bn',
}


class Command(OrganizationCommand):
    help = "Seed the company's details and its cash memo settings (the demo paper and stationery shop)"

    def handle(self, *args, **options):
        org = current_organization()
        for field, value in COMPANY.items():
            setattr(org, field, value)
        org.memo = MEMO
        org.save()
        self.stdout.write(self.style.SUCCESS(f'Company: {org.name} (memo in Bangla)'))
