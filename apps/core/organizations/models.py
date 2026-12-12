"""
Organizations (the companies using the ERP) and who belongs to which.

A user is one login (email + password) for the whole platform. A Membership says what they are in one
organization: admin, general staff with a role, or a customer / vendor portal login. A user can belong
to several organizations and switch between them; platform admins (superusers) can open any of them.
"""
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from common.models import BaseModel


MEMO_FIELDS = {
    'shop_name': 120,      # the big name on top (default: the company name)
    'top_line': 120,       # e.g. বিসমিল্লাহির রাহমানির রাহিম
    'title': 60,           # e.g. ক্যাশ মেমো (default: "Cash memo" in the memo's language)
    'proprietor': 200,     # e.g. প্রোঃ মোঃ শহিদুল ইসলাম
    'phones': 120,         # e.g. 01711-412435, 01700-851712 (default: the company phone)
    'tagline': 300,        # what the shop sells
    'footer_note': 200,    # e.g. বিক্রিত মাল ফেরত লওয়া হয় না
    'language': 5,         # en / bn (default: the company's language)
}


class Organization(BaseModel):
    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=60, unique=True, help_text='Short name used in links, e.g. the portal.')

    # company details, printed on invoices and receipts
    legal_name = models.CharField(max_length=200, blank=True, default='')
    email = models.EmailField(blank=True, default='')
    phone = models.CharField(max_length=30, blank=True, default='')
    address = models.TextField(blank=True, default='')
    tax_number = models.CharField(max_length=50, blank=True, default='', help_text='BIN / VAT / tax number.')
    website = models.CharField(max_length=200, blank=True, default='')

    # how numbers, money and dates work
    currency = models.CharField(max_length=3, default='BDT', help_text='ISO code, e.g. BDT, USD.')
    currency_symbol = models.CharField(max_length=5, default='৳')
    timezone = models.CharField(max_length=50, default='Asia/Dhaka')
    LANGUAGE_CHOICES = [('en', 'English'), ('bn', 'বাংলা')]
    language = models.CharField(max_length=5, choices=LANGUAGE_CHOICES, default='en',
                                help_text="The app's language for this company; each user can still pick their own.")
    fiscal_year_start_month = models.PositiveSmallIntegerField(
        default=7, validators=[MinValueValidator(1), MaxValueValidator(12)], help_text='7 = July (Bangladesh).')
    # the printed cash memo (ক্যাশ মেমো) after a sale: see MEMO_FIELDS; empty = left out / the defaults
    memo = models.JSONField(default=dict, blank=True)
    number_prefixes = models.JSONField(
        default=dict, blank=True, help_text='Own document prefixes, e.g. {"SO": "INV"} makes INV-0001.')

    # what platform admins took away from this organization (module / feature keys, see apps/core/system):
    # its own admins don't see them and can't turn them on. A module added later is available everywhere.
    blocked_modules = models.JSONField(default=list, blank=True)
    blocked_features = models.JSONField(default=list, blank=True)

    is_active = models.BooleanField(default=True, help_text='Switched off: nobody but platform admins can use it.')
    setup_completed_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name='+')

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    @property
    def setup_completed(self):
        return self.setup_completed_at is not None

    def prefix(self, default):
        """The document prefix this organization uses instead of `default` ('SO', 'PO', …)."""
        return (self.number_prefixes or {}).get(default) or default


class Membership(BaseModel):
    """What one user is in one organization."""
    STAFF_TYPES = ('admin', 'general')
    USER_TYPE_CHOICES = [
        ('admin', 'Admin'),          # everything here, and manages users, roles and settings
        ('general', 'General'),      # staff: what their role allows
        ('customer', 'Customer'),    # portal login of a customer record
        ('vendor', 'Vendor'),        # portal login of a supplier record
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='memberships')
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name='memberships')
    user_type = models.CharField(max_length=20, choices=USER_TYPE_CHOICES, default='general', db_index=True)
    role = models.ForeignKey('identity.Role', on_delete=models.SET_NULL, null=True, blank=True,
                             related_name='memberships')
    is_active = models.BooleanField(default=True, help_text='Switched off: cannot sign in to this organization.')
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['organization__name']
        constraints = [models.UniqueConstraint(fields=['user', 'organization'], name='one_membership_per_org')]

    def __str__(self):
        return f"{self.user} in {self.organization} ({self.user_type})"

    @property
    def is_staff(self):
        return self.user_type in self.STAFF_TYPES
