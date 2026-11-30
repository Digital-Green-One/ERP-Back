from django.db import transaction

from .. import registry
from ..models import ModuleState
from .availability import AvailabilityService, is_platform_admin
from .base import _user


class ModuleService:

    @staticmethod
    def enabled_map(as_platform_admin=False):
        """
        {module key: on?} for every module, in one query. A module is on only if the platform lets the
        organization have it (not checked for a platform admin), its admin hasn't turned it off, and all
        it needs is on too.
        """
        available = AvailabilityService.module_map(as_platform_admin=as_platform_admin)
        overrides = dict(ModuleState.objects.values_list('key', 'enabled'))
        result = {}

        def effective(key):
            if key not in result:
                module = registry.get_module(key)
                on = available[key] and (True if module.required else overrides.get(key, True))
                result[key] = on and all(effective(dep) for dep in module.depends)
            return result[key]

        for key in registry.modules():
            effective(key)
        return result

    @staticmethod
    def is_enabled(key):
        if registry.get_module(key) is None:
            return True     # not a module (e.g. Django's own apps): never gated
        return ModuleService.enabled_map()[key]

    @staticmethod
    @transaction.atomic
    def set_enabled(key, enabled, user=None):
        module = registry.get_module(key)
        if module is None:
            raise ValueError(f"Unknown module '{key}'.")
        platform = is_platform_admin(user)
        states = ModuleService.enabled_map(as_platform_admin=platform)
        if enabled:
            if not AvailabilityService.module_map(as_platform_admin=platform)[key]:
                raise ValueError(f"{module.name} is not available for this company: a platform admin can add it.")
            off = [dep for dep in module.depends if not states[dep]]
            if off:
                raise ValueError(f"Turn on {_names(off)} first: {module.name} needs it.")
        else:
            if module.required:
                raise ValueError(f"{module.name} is part of the core system and cannot be turned off.")
            on = [d for d in registry.dependents(key) if states[d]]
            if on:
                raise ValueError(f"Turn off {_names(on)} first: it needs {module.name}.")
        state, _ = ModuleState.objects.update_or_create(
            key=key, defaults={'enabled': enabled, 'updated_by': _user(user)},
        )
        return state

    @staticmethod
    def describe(key, states=None, available=None):
        module = registry.get_module(key)
        states = states if states is not None else ModuleService.enabled_map()
        available = available if available is not None else AvailabilityService.module_map()
        return {
            'key': module.key,
            'name': module.name,
            'domain': module.domain,
            'service': module.service,
            'domain_name': registry.DOMAINS[module.domain],
            'description': module.description,
            'depends': list(module.depends),
            'dependents': [d for d in registry.dependents(key) if available[d]],
            'required': module.required,
            'enabled': states[key],
            'available': available[key],
            'features': [f.key for f in registry.features().values() if f.module == key],
        }


def module_enabled(key):
    return ModuleService.is_enabled(key)


def _names(keys):
    return ', '.join(registry.get_module(k).name for k in keys)
