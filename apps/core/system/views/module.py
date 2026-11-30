from rest_framework import viewsets
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from common.permissions import IsAdmin
from .. import registry
from ..models import FeatureState
from ..serializers import ModuleUpdateSerializer, FeatureUpdateSerializer
from ..services import AvailabilityService, ModuleService, FeatureService, is_platform_admin


ADMIN_ONLY = [IsAuthenticated, IsAdmin]


def _shown(request, available):
    """What the platform took away from this company is hidden from its admins (platform admins see it)."""
    return available or is_platform_admin(request.user)


class ModuleViewSet(viewsets.ViewSet):
    """Turn modules on and off (admin). PATCH /system/modules/<key>/ {"enabled": false}"""
    permission_classes = ADMIN_ONLY
    lookup_field = 'key'
    lookup_value_regex = '[a-z_]+'

    def list(self, request):
        states = ModuleService.enabled_map(as_platform_admin=is_platform_admin(request.user))
        available = AvailabilityService.module_map()
        return Response([ModuleService.describe(key, states, available) for key in registry.modules()
                         if _shown(request, available[key])])

    def retrieve(self, request, key=None):
        self._module(request, key)
        return Response(self._describe(request, key))

    def partial_update(self, request, key=None):
        self._module(request, key)
        serializer = ModuleUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ModuleService.set_enabled(key, serializer.validated_data['enabled'], request.user)
        return Response(self._describe(request, key))

    @staticmethod
    def _describe(request, key):
        return ModuleService.describe(key, ModuleService.enabled_map(as_platform_admin=is_platform_admin(request.user)))

    @staticmethod
    def _module(request, key):
        module = registry.get_module(key)
        if module is None or not _shown(request, AvailabilityService.module_map()[key]):
            raise NotFound(f"Unknown module '{key}'.")
        return module


class FeatureViewSet(viewsets.ViewSet):
    """
    Feature switches and settings (admin).
    PATCH /system/features/<key>/ {"enabled": true, "config": {"max_discount_percent": 10}}
    PATCH /system/features/<key>/ {"reset": true}   → back to the defaults
    """
    permission_classes = ADMIN_ONLY
    lookup_field = 'key'
    lookup_value_regex = '[a-z_]+\\.[a-z_]+'

    def list(self, request):
        states = {s.key: s for s in FeatureState.objects.all()}
        platform = is_platform_admin(request.user)
        module_states = ModuleService.enabled_map(as_platform_admin=platform)
        rows = [FeatureService.describe(key, states, module_states, platform) for key in registry.features()]
        return Response([row for row in rows if _shown(request, row['available'])])

    def retrieve(self, request, key=None):
        self._feature(request, key)
        return Response(FeatureService.describe(key, as_platform_admin=is_platform_admin(request.user)))

    def partial_update(self, request, key=None):
        self._feature(request, key)
        serializer = FeatureUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if data['reset']:
            FeatureService.reset(key, request.user)
        else:
            FeatureService.update(key, enabled=data.get('enabled'), config=data.get('config'), user=request.user)
        return Response(FeatureService.describe(key, as_platform_admin=is_platform_admin(request.user)))

    @staticmethod
    def _feature(request, key):
        try:
            feature = registry.get_feature(key)
        except LookupError:
            raise NotFound(f"Unknown feature '{key}'.") from None
        if not _shown(request, AvailabilityService.feature_available(key)):
            raise NotFound(f"Unknown feature '{key}'.")
        return feature
