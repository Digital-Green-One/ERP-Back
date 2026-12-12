from django.contrib.auth.models import AbstractBaseUser, PermissionsMixin, BaseUserManager
from django.db import models

from apps.core.organizations.models import Membership
from common.models import BaseModel, TenantModel
from common.tenancy import TenantMixin, current_organization_id


class AccessGroup(TenantModel):
    """
    A named set of permission codes ('sales.orders.confirm', …; the list lives in
    apps/core/system/access.py). Roles are given groups; a user gets the codes of their role's groups.
    """
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True, default='')
    module = models.CharField(max_length=50, blank=True, default='',
                              help_text='The area it is about, e.g. sales (only for sorting and filtering).')
    permissions = models.JSONField(default=list, blank=True)
    for_everyone = models.BooleanField(default=False, help_text='Every general user has it, whatever their role.')
    is_default = models.BooleanField(default=False, editable=False,
                                     help_text='Made by seed_access from the built-in defaults.')

    class Meta:
        ordering = ['name']
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='accessgroup_name_per_org'),
        ]

    def __str__(self):
        return self.name


class Role(TenantMixin, models.Model):
    name = models.CharField(max_length=50)
    description = models.TextField(blank=True, default='')
    groups = models.ManyToManyField(AccessGroup, blank=True, related_name='roles')

    class Meta:
        ordering = ['-id']   # newest first, like every list
        constraints = [
            models.UniqueConstraint(fields=['organization', 'name'], name='role_name_per_org'),
        ]

    def __str__(self):
        return self.name


class UserManager(BaseUserManager):

    def create_user(self, email, password=None, user_type=None, role=None, organization=None, **extra):
        """
        A login. With user_type (and role), also its membership: in `organization`, or else the current one.
        """
        if not email:
            raise ValueError('Email required')
        email = self.normalize_email(email)
        user = self.model(email=email, **extra)
        user.set_password(password)
        user.save()
        if user_type or role:
            user.join(organization, user_type or 'general', role)
        return user

    def create_superuser(self, email, password=None, **extra):
        extra.setdefault('is_staff', True)
        extra.setdefault('is_superuser', True)
        return self.create_user(email, password, **extra)


class User(AbstractBaseUser, PermissionsMixin, BaseModel):
    """
    One login for the whole platform. What the person is in an organization (admin, general staff with a
    role, customer, vendor) is their Membership there; `user_type`, `role`, `customer_profile` … below
    answer for the organization being worked in. Superusers are platform admins: admin in every organization.
    """
    STAFF_TYPES = Membership.STAFF_TYPES
    USER_TYPE_CHOICES = Membership.USER_TYPE_CHOICES

    employee_id = models.CharField(max_length=20, unique=True, blank=True, null=True)
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True, default='')
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=20, blank=True, default='')
    # the organization they last worked in: opened again at the next sign-in
    current_organization = models.ForeignKey('organizations.Organization', on_delete=models.SET_NULL, null=True,
                                             blank=True, related_name='+')

    is_active = models.BooleanField(default=True, help_text='Off: cannot sign in anywhere (platform level).')
    is_staff = models.BooleanField(default=False)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['first_name']

    objects = UserManager()

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.first_name} {self.last_name}"

    @property
    def full_name(self):
        return f"{self.first_name} {self.last_name}".strip()

    @property
    def is_platform_admin(self):
        return self.is_superuser

    # ── in the current organization ──

    def membership_in(self, organization_id):
        """Their Membership in that organization (active or not), read once."""
        if organization_id is None:
            return None
        cache = self.__dict__.setdefault('_memberships', {})
        if organization_id not in cache:
            cache[organization_id] = (Membership.objects.filter(user=self, organization_id=organization_id)
                                      .select_related('role').first())
        return cache[organization_id]

    def forget_memberships(self):
        """Read memberships (and permissions) again: after they were changed."""
        self.__dict__.pop('_memberships', None)
        self.__dict__.pop('_access_codes', None)

    @property
    def membership(self):
        """Their active membership in the current organization, or None."""
        m = self.membership_in(current_organization_id())
        return m if m is not None and m.is_active else None

    @property
    def user_type(self):
        m = self.membership
        if m is not None:
            return m.user_type
        if self.is_superuser and current_organization_id() is not None:
            return 'admin'
        return None

    @property
    def role(self):
        m = self.membership
        return m.role if m is not None and m.user_type == 'general' else None

    @property
    def role_id(self):
        role = self.role
        return role.id if role else None

    @property
    def is_staff_user(self):
        return self.user_type in self.STAFF_TYPES

    @property
    def customer_profile(self):
        """This organization's customer record of this login, or None."""
        from apps.commerce.sales.models import Customer
        return Customer.objects.filter(user=self).first() if self.user_type == 'customer' else None

    @property
    def vendor_profile(self):
        """This organization's supplier record of this login, or None."""
        from apps.scm.purchases.models import Supplier
        return Supplier.objects.filter(user=self).first() if self.user_type == 'vendor' else None

    def join(self, organization=None, user_type='general', role=None, is_active=True):
        """Make (or update) their membership in `organization` (default: the current one)."""
        org_id = getattr(organization, 'pk', organization) or current_organization_id()
        if org_id is None:
            raise ValueError('No organization to add this user to.')
        membership, _ = Membership.objects.update_or_create(
            user=self, organization_id=org_id,
            defaults={'user_type': user_type, 'role': role if user_type == 'general' else None,
                      'is_active': is_active},
        )
        if self.current_organization_id is None:
            self.current_organization_id = org_id
            self.save(update_fields=['current_organization', 'updated_at'])
        self.forget_memberships()
        return membership
