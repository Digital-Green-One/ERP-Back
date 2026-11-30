from rest_framework import serializers

from apps.core.system import access as system_access, registry
from apps.core.system.services import ModuleService
from common.serializers import ModelSerializer
from ..models import AccessGroup, Role


def off_modules():
    """
    Modules that are off here (turned off by the company's admin, or not available to the company).
    Their permissions and groups are not shown or given out, but are kept: they work again when it's back.
    """
    return {key for key, on in ModuleService.enabled_map().items() if not on}


def code_shown(code, off):
    return code.split('.', 1)[0] not in off       # codes are '<module>.<thing>.<action>'


def group_shown(group, off):
    return group.module not in off


class AccessGroupSerializer(ModelSerializer):
    roles = serializers.PrimaryKeyRelatedField(many=True, queryset=Role.objects.all(), required=False)

    class Meta:
        model = AccessGroup
        fields = ['id', 'name', 'description', 'module', 'permissions', 'for_everyone', 'is_default',
                  'roles', 'created_at', 'updated_at']
        read_only_fields = ['is_default', 'created_at', 'updated_at']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        off = self._off
        data['permissions'] = [c for c in data['permissions'] if code_shown(c, off)]
        return data

    @property
    def _off(self):
        if '_off' not in self.context:
            self.context['_off'] = off_modules()
        return self.context['_off']

    def validate_permissions(self, codes):
        known = set(system_access.catalog())
        # codes this group already had that no longer exist (an API was removed or renamed) just drop off
        had = set(self.instance.permissions) if self.instance else set()
        codes = {c for c in codes if c in known or c not in had}
        unknown = sorted(set(codes) - known)
        if unknown:
            raise serializers.ValidationError(f"Unknown permissions: {', '.join(unknown)}")
        off = self._off
        # what is off here can't be given out, and what the group had of it stays (the screen doesn't show it)
        hidden = sorted(c for c in codes - had if not code_shown(c, off))
        if hidden:
            raise serializers.ValidationError(f"Not available here: {', '.join(hidden)}")
        kept = {c for c in had if c in known and not code_shown(c, off)}
        return sorted(codes | kept)

    def validate_module(self, key):
        if key and not registry.get_module(key):
            raise serializers.ValidationError(f"Unknown module '{key}'.")
        if key and key in self._off and key != getattr(self.instance, 'module', None):
            raise serializers.ValidationError(f"Not available here: {registry.get_module(key).name}.")
        return key


class RoleSerializer(ModelSerializer):
    groups = serializers.PrimaryKeyRelatedField(many=True, queryset=AccessGroup.objects.all(), required=False)
    group_names = serializers.SerializerMethodField()
    user_count = serializers.IntegerField(read_only=True, required=False)
    permissions = serializers.SerializerMethodField()

    class Meta:
        model = Role
        fields = ['id', 'name', 'description', 'groups', 'group_names', 'user_count', 'permissions']

    @property
    def _off(self):
        if '_off' not in self.context:
            self.context['_off'] = off_modules()
        return self.context['_off']

    def to_representation(self, instance):
        data = super().to_representation(instance)
        shown = {str(g.id) for g in instance.groups.all() if group_shown(g, self._off)}
        data['groups'] = [g for g in data['groups'] if str(g) in shown]
        return data

    def get_group_names(self, obj):
        return [g.name for g in obj.groups.all() if group_shown(g, self._off)]

    def get_permissions(self, obj):
        """What a general user with this role can do here: its groups plus the groups for everyone."""
        everyone = AccessGroup.objects.filter(for_everyone=True).values_list('permissions', flat=True)
        own = [g.permissions for g in obj.groups.all()]
        return sorted({code for codes in [*own, *everyone] for code in codes if code_shown(code, self._off)})

    def validate_groups(self, groups):
        had = set(self.instance.groups.all()) if self.instance else set()
        hidden = [g.name for g in groups if g not in had and not group_shown(g, self._off)]
        if hidden:
            raise serializers.ValidationError(f"Not available here: {', '.join(hidden)}")
        return groups

    def update(self, instance, validated_data):
        if 'groups' in validated_data:
            # groups of modules that are off here aren't on the screen: keep the ones the role had
            kept = [g for g in instance.groups.all() if not group_shown(g, self._off)]
            validated_data['groups'] = list({g.id: g for g in [*validated_data['groups'], *kept]}.values())
        return super().update(instance, validated_data)
