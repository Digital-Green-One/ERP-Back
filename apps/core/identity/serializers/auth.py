from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.serializers import TokenObtainSerializer
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.organizations.serializers import OrganizationSummarySerializer
from apps.core.organizations.services import OrganizationService
from common.sequences import next_number
from common.serializers import ModelSerializer
from common.tenancy import current_organization, current_organization_id, use_organization
from ..access import is_admin, permission_codes
from ..models import User
from ..services.session import start_session
from .base import linked_profile


class RegisterSerializer(serializers.Serializer):
    """Public self sign-up. Always creates a retail *customer* account — never staff."""
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100, required=False, default='')
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=20)
    address = serializers.CharField(required=False, default='')
    password = serializers.CharField(write_only=True, min_length=8)

    def validate(self, attrs):
        if current_organization_id() is None:
            raise serializers.ValidationError('Open the sign-up page from the company\'s portal link.')
        # A login from another company of the group: same email and password, a customer here too
        login = User.objects.filter(email__iexact=attrs['email']).first()
        if login is not None:
            if login.membership_in(current_organization_id()) is not None:
                raise serializers.ValidationError({'email': 'You already have an account here. Please log in.'})
            if not login.check_password(attrs['password']):
                raise serializers.ValidationError(
                    {'email': 'This email already has a login: sign up with its password, or log in.'})
        else:
            validate_password(attrs['password'])
        attrs['login'] = login
        # Bought before as a walk-in / phone customer? Link the login to that record instead of a duplicate.
        from apps.commerce.sales.services import CustomerService

        existing = CustomerService.find(attrs['phone'], attrs['email'])
        if existing and existing.user_id:
            raise serializers.ValidationError(
                {'phone': 'This phone / email already has an account. Please log in.'}
            )
        attrs['existing_customer'] = existing
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        from apps.commerce.sales.models import Customer

        existing = validated_data.pop('existing_customer', None)
        user = validated_data.pop('login', None)
        if user is not None:
            user.join(None, 'customer')
        else:
            user = User.objects.create_user(
                email=validated_data['email'],
                password=validated_data['password'],
                first_name=validated_data['first_name'],
                last_name=validated_data['last_name'],
                phone=validated_data['phone'],
                user_type='customer',
            )
        if existing:
            existing.user = user
            existing.email = existing.email or user.email
            existing.address = existing.address or validated_data['address']
            existing.save(update_fields=['user', 'email', 'address', 'updated_at'])
            return user
        Customer.objects.create(
            customer_code=next_number('CUS', Customer, 'customer_code'),
            name=user.full_name,
            phone=validated_data['phone'],
            email=user.email,
            address=validated_data['address'],
            type='retail',
            user=user,
        )
        return user

    def to_representation(self, instance):
        return ProfileSerializer(instance).data


class ProfileSerializer(ModelSerializer):
    """The signed-in user as they are in the current organization: type, role, permissions."""
    role = serializers.CharField(source='role.name', read_only=True, default=None)
    user_type = serializers.CharField(read_only=True)
    full_name = serializers.CharField(read_only=True)
    profile = serializers.SerializerMethodField()
    is_admin = serializers.SerializerMethodField()
    is_platform_admin = serializers.BooleanField(read_only=True)
    permissions = serializers.SerializerMethodField()
    organization = serializers.SerializerMethodField()
    organizations = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'email', 'first_name', 'last_name', 'full_name', 'phone',
            'user_type', 'employee_id', 'role', 'profile', 'last_login', 'created_at',
            'is_admin', 'is_platform_admin', 'permissions', 'organization', 'organizations',
        ]
        read_only_fields = ['id', 'email', 'employee_id', 'last_login', 'created_at']

    def get_profile(self, obj):
        return linked_profile(obj)

    def get_is_admin(self, obj):
        return is_admin(obj)

    def get_permissions(self, obj):
        """Every permission code this user holds here; the app shows only what these allow."""
        return sorted(permission_codes(obj))

    def get_organization(self, obj):
        org = current_organization()
        return OrganizationSummarySerializer(org).data if org else None

    def get_organizations(self, obj):
        """Where they can switch to: each organization and what they are there."""
        memberships = {m.organization_id: m for m in OrganizationService.memberships(obj)}
        rows = []
        for org in OrganizationService.openable(obj):
            m = memberships.get(org.id)
            rows.append({
                **OrganizationSummarySerializer(org).data,
                'user_type': m.user_type if m else 'admin',     # no membership: a platform admin
                'role': m.role.name if m and m.role and m.user_type == 'general' else None,   # roles: general staff
                'platform_access': m is None,
            })
        return rows


class ChangePasswordSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True, min_length=8)

    def validate_old_password(self, value):
        if not self.context['request'].user.check_password(value):
            raise serializers.ValidationError('Current password is incorrect.')
        return value

    def validate_new_password(self, value):
        validate_password(value, self.context['request'].user)
        return value


class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class LoginSerializer(TokenObtainSerializer):
    """
    Email + password, and optionally `organization` (id or short name) and `audience`
    ('staff' for the ERP, 'portal' for customers / vendors). Opens the organization asked for, else the
    one they used last, else the first they belong to.
    """
    token_class = RefreshToken
    organization = serializers.CharField(required=False, allow_blank=True, write_only=True)
    audience = serializers.ChoiceField(choices=['staff', 'portal'], required=False, write_only=True)

    def validate(self, attrs):
        super().validate(attrs)          # checks email + password; sets self.user
        user = self.user
        audience = attrs.get('audience')
        try:
            org = OrganizationService.choose(user, attrs.get('organization'), audience)
        except PermissionError as e:
            raise AuthenticationFailed(str(e)) from None
        if org is None:
            if audience and OrganizationService.openable(user).exists():
                where = 'the customer / vendor portal' if audience == 'staff' else 'the staff sign-in page'
                raise AuthenticationFailed(f'This login is for {where}.')
            raise AuthenticationFailed('This login is not part of any organization yet.')
        with use_organization(org):
            if not user.is_staff_user and linked_profile(user) is None:
                raise AuthenticationFailed('This account is not linked to an active customer/vendor record.')
            profile = user.customer_profile or user.vendor_profile
            if profile is not None and not profile.is_active:
                raise AuthenticationFailed('This account is not linked to an active customer/vendor record.')
        return start_session(user, org, audience)


class SwitchOrganizationSerializer(serializers.Serializer):
    organization = serializers.CharField()
