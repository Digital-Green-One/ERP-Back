from django.db import IntegrityError, transaction

from apps.core.audit.request_log import log_action
from common.phone import normalize_phone
from common.sequences import next_number
from ..models import Customer
from .base import WALK_IN_CODE


class CustomerService:

    @staticmethod
    def find(phone='', email=''):
        """Find a customer by phone (any format) or, failing that, by email."""
        customers = Customer.objects.exclude(customer_code=WALK_IN_CODE)
        normalized = normalize_phone(phone)
        if normalized:
            customer = customers.filter(phone_normalized=normalized).first()
            if customer:
                return customer
        if email:
            return customers.filter(email__iexact=email.strip()).order_by('created_at').first()
        return None

    @staticmethod
    def find_or_create(phone='', name='', email='', address='', type='retail', user=None):
        """
        Use the existing customer with this phone / email, or create one on the spot.
        Returns (customer, created).
        """
        normalized = normalize_phone(phone)
        if not normalized and not email:
            raise ValueError('Give the customer phone or email.')
        if normalized and len(normalized) < 6:
            raise ValueError(f"'{phone}' is not a valid phone number.")

        customer = CustomerService.find(phone, email)
        if customer:
            if not customer.is_active:
                raise ValueError(f"Customer {customer.customer_code} is inactive.")
            return customer, False
        if not normalized:
            raise ValueError('A phone number is needed to add a new customer.')

        try:
            with transaction.atomic():
                customer = Customer.objects.create(
                    customer_code=next_number('CUS', Customer, 'customer_code'),
                    name=(name or '').strip() or f"Customer {normalized}",
                    phone=normalized,
                    email=(email or '').strip(),
                    address=address or '',
                    type=type or 'retail',
                    auto_created=True,
                )
        except IntegrityError:
            # Someone added the same phone at the same moment: use theirs
            return Customer.objects.get(phone_normalized=normalized), False

        log_action(
            user, 'auto_create', 'sales.Customer', customer.id,
            new_values={'customer_code': customer.customer_code, 'name': customer.name,
                        'phone': customer.phone, 'email': customer.email},
        )
        return customer, True

    @staticmethod
    def resolve(customer_id=None, customer_data=None, user=None):
        """customer_id → that customer; customer_data → find or create; neither → None."""
        if customer_id:
            return Customer.objects.get(id=customer_id), False
        if customer_data:
            return CustomerService.find_or_create(user=user, **customer_data)
        return None, False
