from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import BasePermission

from . import registry
from .services import AvailabilityService, FeatureService, ModuleService, is_platform_admin


def module_required(key):
    """Permission class: the view only works while the module is on (for views that live in another app)."""

    class ModuleRequired(BasePermission):

        def has_permission(self, request, view):
            platform = is_platform_admin(request.user)
            if not ModuleService.enabled_map(as_platform_admin=platform)[key]:
                module = registry.get_module(key)
                if not AvailabilityService.module_map(as_platform_admin=platform)[key]:
                    raise PermissionDenied(f"{module.name} is not available for this company.")
                raise PermissionDenied(f"The {module.name} module is turned off.")
            return True

    ModuleRequired.__name__ = f"ModuleRequired[{key}]"
    return ModuleRequired


def feature_required(key):
    """Permission class: the view only works while the feature (and its module) is on."""

    class FeatureRequired(BasePermission):

        def has_permission(self, request, view):
            if not FeatureService.is_enabled(key, as_platform_admin=is_platform_admin(request.user)):
                # raised here so anonymous callers (e.g. sign-up) get "turned off", not "log in first"
                name = registry.get_feature(key).name
                if not AvailabilityService.feature_available(key):
                    raise PermissionDenied(f"{name} is not available for this company.")
                raise PermissionDenied(f"{name} is turned off.")
            return True

    FeatureRequired.__name__ = f"FeatureRequired[{key}]"
    return FeatureRequired
