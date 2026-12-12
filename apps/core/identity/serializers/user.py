from django.contrib.auth.password_validation import validate_password
from django.db import transaction
from rest_framework import serializers

from apps.core.organizations.models import Membership
from common.serializers import ModelSerializer
from common.tenancy import current_organization_id
from ..models import Role, User
from .base import linked_profile

LOGIN_FIELDS = ('first_name', 'last_name', 'email', 'phone', 'employee_id', 'password')


def admins_left(organization_id, without_user_id):
    """Other active admins of the organization (every organization keeps at least one)."""
    return Membership.objects.filter(organization_id=organization_id, user_type='admin', is_active=True,
                                     user__is_active=True).exclude(user_id=without_user_id).exists()


class UserSerializer(ModelSerializer):
    """
    The staff logins of the current organization: 'admin' (everything here) or 'general' (what the role
    allows). Type, role and on/off are their membership here; customer and vendor logins are made from
    the customer / supplier record. An email that already has a login (another company of the group)
    is added to this organization as it is: its password stays theirs.
    """
    user_type = serializers.ChoiceField(choices=[c for c in Membership.USER_TYPE_CHOICES
                                                 if c[0] in Membership.STAFF_TYPES], default='general')
    role = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all(), required=False, allow_null=True)
    role_name = serializers.SerializerMethodField()
    is_active = serializers.BooleanField(required=False, default=True)
    full_name = serializers.CharField(read_only=True)
    password = serializers.CharField(write_only=True, min_length=8, required=False)
    profile = serializers.SerializerMethodField()
    other_organizations = serializers.SerializerMethodField()
    email = serializers.EmailField()

    class Meta:
        model = User
        fields = [
            'id', 'employee_id', 'first_name', 'last_name', 'full_name',
            'email', 'phone', 'user_type', 'role', 'role_name',
            'is_active', 'is_staff', 'password', 'profile', 'other_organizations',
            'last_login', 'created_at',
        ]
        read_only_fields = ['is_staff', 'last_login', 'created_at']

    # ── read: the membership here ──

    def _membership(self, user):
        return user.membership_in(current_organization_id())

    def to_representation(self, instance):
        data = super().to_representation(instance)
        m = self._membership(instance)
        data['user_type'] = m.user_type if m else ('admin' if instance.is_superuser else None)
        data['role'] = m.role_id if m and m.user_type == 'general' else None
        data['is_active'] = bool(instance.is_active and (m.is_active if m else instance.is_superuser))
        return data

    def get_role_name(self, obj):
        m = self._membership(obj)
        return m.role.name if m and m.role and m.user_type == 'general' else None

    def get_profile(self, obj):
        return linked_profile(obj)

    def get_other_organizations(self, obj):
        """How many other organizations this login belongs to (its name, email and password are shared)."""
        return Membership.objects.filter(user=obj).exclude(organization_id=current_organization_id()).count()

    # ── checks ──

    def validate_email(self, value):
        taken = User.objects.filter(email__iexact=value)
        if self.instance is not None and taken.exclude(id=self.instance.id).exists():
            raise serializers.ValidationError('Another login uses this email.')
        return value

    def validate(self, attrs):
        org_id = current_organization_id()
        request = self.context.get('request')
        user = self.instance
        if user is None:
            existing = User.objects.filter(email__iexact=attrs['email']).first()
            if existing is not None and existing.membership_in(org_id) is not None:
                raise serializers.ValidationError({'email': 'This login is already in this organization.'})
            if existing is None and not attrs.get('password'):
                raise serializers.ValidationError({'password': 'Password is required for new users.'})
            if existing is None:
                validate_password(attrs['password'])
            attrs['existing'] = existing
        else:
            m = self._membership(user)
            if m is not None and not m.is_staff:
                raise serializers.ValidationError({'user_type': 'Customer and vendor logins stay portal logins.'})
            shared = Membership.objects.filter(user=user).exclude(organization_id=org_id).exists()
            changing_login = [f for f in LOGIN_FIELDS if f in attrs
                              and (f == 'password' or attrs[f] != getattr(user, f))]
            if shared and changing_login and not (request and request.user.is_superuser):
                raise serializers.ValidationError(
                    'This login is also used in another organization: only a platform admin can change its '
                    f"{', '.join(changing_login).replace('_', ' ')}.")
            if m is not None and m.user_type == 'admin':
                losing = attrs.get('user_type', 'admin') != 'admin' or attrs.get('is_active') is False
                if losing and not admins_left(org_id, user.id):
                    raise serializers.ValidationError('This is the last active admin: make another admin first.')
        user_type = attrs.get('user_type') or (self._membership(user).user_type if user else 'general')
        if user_type == 'admin':
            attrs['role'] = None
        return attrs

    # ── write: the login, and its membership here ──

    @transaction.atomic
    def create(self, validated_data):
        existing = validated_data.pop('existing', None)
        user_type = validated_data.pop('user_type', 'general')
        role = validated_data.pop('role', None)
        is_active = validated_data.pop('is_active', True)
        password = validated_data.pop('password', None)
        if existing is not None:
            user = existing
        else:
            user = User(**validated_data)
            user.set_password(password)
            user.save()
        user.join(None, user_type, role, is_active)
        return user

    @transaction.atomic
    def update(self, instance, validated_data):
        m = self._membership(instance)
        membership = {k: validated_data.pop(k) for k in ('user_type', 'role', 'is_active') if k in validated_data}
        password = validated_data.pop('password', None)
        user = super().update(instance, validated_data)
        if password:
            user.set_password(password)
            user.save(update_fields=['password'])
        if membership:
            user.join(None, membership.get('user_type', m.user_type if m else 'general'),
                      membership.get('role', m.role if m else None),
                      membership.get('is_active', m.is_active if m else True))
        return user


class SetPasswordSerializer(serializers.Serializer):
    new_password = serializers.CharField(write_only=True, min_length=8)
