from django.db import transaction

from .. import registry
from ..models import FeatureState
from .availability import AvailabilityService, is_platform_admin
from .base import _user
from .module import ModuleService


def _value(v):
    return v() if callable(v) else v


class FeatureService:

    @staticmethod
    def _state(key):
        return FeatureState.objects.filter(key=key).first()

    @staticmethod
    def is_enabled(key, states=None, module_states=None, as_platform_admin=False):
        feature = registry.get_feature(key)
        if module_states is None:
            module_states = ModuleService.enabled_map(as_platform_admin=as_platform_admin)
        if not module_states[feature.module] or not all(module_states[m] for m in feature.requires):
            return False
        if not as_platform_admin and key in AvailabilityService.blocked()[1]:
            return False
        state = states.get(key) if states is not None else FeatureService._state(key)
        if state is not None and state.enabled is not None:
            return state.enabled
        return bool(_value(feature.default))

    @staticmethod
    def config(key, states=None):
        feature = registry.get_feature(key)
        values = {name: _value(default) for name, default in feature.config.items()}
        state = states.get(key) if states is not None else FeatureService._state(key)
        if state is not None:
            values.update({k: v for k, v in state.config.items() if k in values})
        return values

    @staticmethod
    @transaction.atomic
    def update(key, enabled=None, config=None, user=None):
        """Change on/off and/or some settings. Settings must exist and keep their type."""
        feature = registry.get_feature(key)
        if not AvailabilityService.feature_available(key, as_platform_admin=is_platform_admin(user)):
            raise ValueError(f"{feature.name} is not available for this company: a platform admin can add it.")
        state, _ = FeatureState.objects.get_or_create(key=key)
        if enabled is not None:
            state.enabled = enabled
        if config:
            defaults = {name: _value(default) for name, default in feature.config.items()}
            unknown = set(config) - set(defaults)
            if unknown:
                raise ValueError(f"Unknown setting(s) for {feature.name}: {', '.join(sorted(unknown))}.")
            for name, value in config.items():
                state.config[name] = _same_type(name, value, defaults[name])
        state.updated_by = _user(user)
        state.save()
        return state

    @staticmethod
    @transaction.atomic
    def reset(key, user=None):
        """Back to the defaults declared in the manifest."""
        registry.get_feature(key)
        FeatureState.objects.filter(key=key).delete()

    @staticmethod
    def describe(key, states=None, module_states=None, as_platform_admin=False):
        feature = registry.get_feature(key)
        states = states if states is not None else {s.key: s for s in FeatureState.objects.all()}
        state = states.get(key)
        return {
            'key': feature.key,
            'name': feature.name,
            'description': feature.description,
            'module': feature.module,
            'requires': list(feature.requires),
            'enabled': FeatureService.is_enabled(key, states, module_states, as_platform_admin),
            'default_enabled': bool(_value(feature.default)),
            'config': FeatureService.config(key, states),
            'default_config': {name: _value(v) for name, v in feature.config.items()},
            'customized': state is not None,
            'available': AvailabilityService.feature_available(key),
        }


def feature_enabled(key):
    return FeatureService.is_enabled(key)


def feature_config(key):
    return FeatureService.config(key)


def _same_type(name, value, default):
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ValueError(f"'{name}' must be true or false.")
        return value
    if isinstance(default, (int, float)):
        if isinstance(value, bool):
            raise ValueError(f"'{name}' must be a number.")
        if not isinstance(value, (int, float)):
            try:
                value = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"'{name}' must be a number.") from None
        return value
    if isinstance(default, str) and not isinstance(value, str):
        raise ValueError(f"'{name}' must be text.")
    if isinstance(default, list) and not isinstance(value, list):
        raise ValueError(f"'{name}' must be a list.")
    return value
