import zoneinfo

from rest_framework import serializers

from common.serializers import ModelSerializer
from ..models import MEMO_FIELDS, Membership, Organization

SETTINGS_FIELDS = [
    'name', 'legal_name', 'email', 'phone', 'address', 'tax_number', 'website',
    'currency', 'currency_symbol', 'timezone', 'language', 'fiscal_year_start_month', 'number_prefixes', 'memo',
]


class OrganizationSummarySerializer(ModelSerializer):
    """Enough to show and switch to an organization."""
    setup_completed = serializers.BooleanField(read_only=True)

    class Meta:
        model = Organization
        fields = ['id', 'name', 'slug', 'currency', 'currency_symbol', 'timezone', 'language', 'is_active',
                  'setup_completed']


class OrganizationSerializer(ModelSerializer):
    """The current organization's details and settings (its admins change them)."""
    setup_completed = serializers.BooleanField(read_only=True)

    class Meta:
        model = Organization
        fields = ['id', 'slug', *SETTINGS_FIELDS, 'is_active', 'setup_completed', 'setup_completed_at', 'created_at']
        read_only_fields = ['id', 'slug', 'is_active', 'setup_completed_at', 'created_at']

    def validate_timezone(self, value):
        if value not in zoneinfo.available_timezones():
            raise serializers.ValidationError(f"Unknown time zone '{value}' (e.g. Asia/Dhaka).")
        return value

    def validate_currency(self, value):
        value = value.strip().upper()
        if len(value) != 3 or not value.isalpha():
            raise serializers.ValidationError('Three letters, e.g. BDT or USD.')
        return value

    def validate_memo(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError('The cash memo settings must be an object.')
        unknown = sorted(set(value) - set(MEMO_FIELDS))
        if unknown:
            raise serializers.ValidationError(f"Unknown memo settings: {', '.join(unknown)}.")
        clean = {}
        for key, limit in MEMO_FIELDS.items():
            text = str(value.get(key) or '').strip()
            if len(text) > limit:
                raise serializers.ValidationError(f"'{key}': at most {limit} characters.")
            if text:
                clean[key] = text
        if clean.get('language', 'en') not in dict(Organization.LANGUAGE_CHOICES):
            raise serializers.ValidationError("'language': en or bn.")
        return clean

    def validate_number_prefixes(self, value):
        if not isinstance(value, dict):
            raise serializers.ValidationError('A list of "default prefix": "own prefix" pairs.')
        clean = {}
        for default, own in value.items():
            own = str(own or '').strip().upper()
            if not own:
                continue
            if not own.replace('-', '').isalnum() or len(own) > 10:
                raise serializers.ValidationError(f"'{own}': letters and digits only, at most 10.")
            clean[str(default).upper()] = own
        return clean


class MembershipSummarySerializer(ModelSerializer):
    """One organization the signed-in user can open, and what they are there."""
    organization = OrganizationSummarySerializer(read_only=True)
    role = serializers.CharField(source='role.name', read_only=True, default=None)

    class Meta:
        model = Membership
        fields = ['organization', 'user_type', 'role', 'last_used_at']


class AdminInputSerializer(serializers.Serializer):
    email = serializers.EmailField()
    first_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True, default='')
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default='')
    password = serializers.CharField(write_only=True, min_length=8, required=False, allow_blank=True)


class PlatformOrganizationSerializer(ModelSerializer):
    """Platform admins: every organization, with who runs it. Creating one needs its first admin."""
    setup_completed = serializers.BooleanField(read_only=True)
    admin = AdminInputSerializer(write_only=True, required=False)
    admins = serializers.SerializerMethodField()
    member_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = Organization
        fields = ['id', 'slug', *SETTINGS_FIELDS, 'is_active', 'setup_completed', 'setup_completed_at',
                  'created_at', 'admin', 'admins', 'member_count', 'blocked_modules', 'blocked_features']
        # what the company may have is changed through …/modules/ (checked against the module registry)
        read_only_fields = ['id', 'setup_completed_at', 'created_at', 'blocked_modules', 'blocked_features']
        extra_kwargs = {'slug': {'required': False}}

    def get_admins(self, obj):
        rows = obj.memberships.filter(user_type='admin', is_active=True).select_related('user')
        return [{'id': str(m.user_id), 'email': m.user.email, 'full_name': m.user.full_name} for m in rows]

    def validate(self, attrs):
        if self.instance is None and not attrs.get('admin'):
            raise serializers.ValidationError({'admin': 'Every organization needs an admin: give their email.'})
        if self.instance is not None and 'admin' in attrs:
            raise serializers.ValidationError({'admin': 'Add more admins from the organization\'s Users page.'})
        return attrs

    def validate_slug(self, value):
        value = value.strip().lower()
        if Organization.objects.filter(slug=value).exclude(id=getattr(self.instance, 'id', None)).exists():
            raise serializers.ValidationError('Another organization uses this short name.')
        return value

    def create(self, validated_data):
        from ..services import OrganizationService

        admin = validated_data.pop('admin')
        name = validated_data.pop('name')
        slug = validated_data.pop('slug', None)
        try:
            return OrganizationService.create(name, admin, created_by=self.context['request'].user, slug=slug,
                                              **validated_data)
        except ValueError as e:
            raise serializers.ValidationError({'admin': str(e)}) from None


class AvailabilityUpdateSerializer(serializers.Serializer):
    """Platform admins: what a company may have. {"modules": {"manufacturing": false}, "features": {...}}"""
    modules = serializers.DictField(child=serializers.BooleanField(), required=False, default=dict)
    features = serializers.DictField(child=serializers.BooleanField(), required=False, default=dict)
