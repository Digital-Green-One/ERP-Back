"""
What each organization may have at all: platform admins take modules and features away from a
company (Organization.blocked_modules / blocked_features). Unavailable means off for everyone in the
company, whatever its own admin chose, and hidden from them; making it available again brings their
choice back.

Platform admins themselves still see and open it there (`as_platform_admin=True`, passed by the
request-level checks: module gate, manifest, settings lists, feature_required). What services decide
on their own (auto-posting, attendance, …) always follows what the company has.
"""
from django.db import transaction

from common.tenancy import current_organization, use_organization
from .. import registry


class AvailabilityService:

    @staticmethod
    def blocked(organization=None):
        """(module keys, feature keys) taken away from the organization (default: the current one)."""
        org = organization if organization is not None else current_organization()
        if org is None:
            return frozenset(), frozenset()
        return frozenset(org.blocked_modules or ()), frozenset(org.blocked_features or ())

    @staticmethod
    def module_map(organization=None, as_platform_admin=False):
        """{module key: available?}. A module is available only if what it needs is available too."""
        blocked = frozenset() if as_platform_admin else AvailabilityService.blocked(organization)[0]
        result = {}

        def available(key):
            if key not in result:
                module = registry.get_module(key)
                allowed = module.required or key not in blocked
                result[key] = allowed and all(available(dep) for dep in module.depends)
            return result[key]

        for key in registry.modules():
            available(key)
        return result

    @staticmethod
    def feature_available(key, module_map=None, organization=None, as_platform_admin=False):
        feature = registry.get_feature(key)
        if module_map is None:
            module_map = AvailabilityService.module_map(organization, as_platform_admin)
        blocked = frozenset() if as_platform_admin else AvailabilityService.blocked(organization)[1]
        return (key not in blocked and module_map[feature.module]
                and all(module_map[m] for m in feature.requires))

    @staticmethod
    def describe(organization):
        """Platform page: every module and feature, what the platform allows and what the company has on."""
        from .feature import FeatureService
        from .module import ModuleService
        from ..models import FeatureState

        blocked_modules, blocked_features = AvailabilityService.blocked(organization)
        available = AvailabilityService.module_map(organization)
        with use_organization(organization):
            enabled = ModuleService.enabled_map()
            states = {s.key: s for s in FeatureState.objects.all()}
            features_on = {key: FeatureService.is_enabled(key, states, enabled) for key in registry.features()}
        return {
            'modules': [
                {
                    'key': m.key, 'name': m.name, 'domain': m.domain, 'service': m.service, 'domain_name': registry.DOMAINS[m.domain],
                    'description': m.description, 'required': m.required, 'depends': list(m.depends),
                    'allowed': m.required or m.key not in blocked_modules,
                    'available': available[m.key],
                    'enabled': enabled[m.key],
                }
                for m in registry.modules().values()
            ],
            'features': [
                {
                    'key': f.key, 'name': f.name, 'description': f.description, 'module': f.module,
                    'requires': list(f.requires),
                    'allowed': f.key not in blocked_features,
                    'available': AvailabilityService.feature_available(f.key, available, organization),
                    'enabled': features_on[f.key],
                }
                for f in registry.features().values()
            ],
        }

    @staticmethod
    @transaction.atomic
    def update(organization, modules=None, features=None):
        """Allow or take away modules / features: {"production": false, "manufacturing": true}."""
        blocked_modules, blocked_features = (set(s) for s in AvailabilityService.blocked(organization))
        for key, allowed in (modules or {}).items():
            module = registry.get_module(key)
            if module is None:
                raise ValueError(f"Unknown module '{key}'.")
            if module.required and not allowed:
                raise ValueError(f"{module.name} is part of the core system: every company has it.")
            (blocked_modules.discard if allowed else blocked_modules.add)(key)
        for key, allowed in (features or {}).items():
            try:
                registry.get_feature(key)
            except LookupError as e:
                raise ValueError(str(e)) from None
            (blocked_features.discard if allowed else blocked_features.add)(key)
        organization.blocked_modules = sorted(blocked_modules)
        organization.blocked_features = sorted(blocked_features)
        organization.save(update_fields=['blocked_modules', 'blocked_features', 'updated_at'])
        return organization


def is_platform_admin(user):
    """Platform admins see everything in every company, also what the platform took away from it."""
    return bool(user is not None and getattr(user, 'is_authenticated', False) and user.is_superuser)


def module_available(key):
    return registry.get_module(key) is None or AvailabilityService.module_map()[key]
