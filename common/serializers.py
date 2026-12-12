"""
The ModelSerializer every app uses.

Codes, numbers and names are unique per organization (UniqueConstraint on organization + field; see
common/tenancy.py). DRF only checks a constraint whose fields are all on the serializer, and
`organization` never is (it comes from the request), so it would skip them and the database would
answer a duplicate with a 500. Here `organization` is taken as given: the check runs on the
organization's own rows (the default manager is filtered to it) and a duplicate is a normal 400.
"""
from rest_framework import serializers
from rest_framework.validators import UniqueValidator


def _is_tenant(model):
    return any(f.name == 'organization' for f in model._meta.concrete_fields)


def _per_org_unique_fields(model):
    """Fields unique per organization on their own: UniqueConstraint(organization, field), no condition."""
    return {
        c.fields[1 - c.fields.index('organization')]
        for c in model._meta.constraints
        if getattr(c, 'fields', None) and len(c.fields) == 2 and 'organization' in c.fields
        and c.condition is None
    }


class ModelSerializer(serializers.ModelSerializer):

    def get_unique_together_constraints(self, model):
        tenant = _is_tenant(model)
        # newer DRF releases (3.18+) add entries to the tuple; pass the extra ones through untouched
        for fields, queryset, condition_fields, condition, *extra in super().get_unique_together_constraints(model):
            if tenant and 'organization' in fields:
                fields = tuple(f for f in fields if f != 'organization')
                if len(fields) == 1 and condition is None:
                    continue    # checked on the field itself (build_standard_field), with a clearer message
            yield (fields, queryset, condition_fields, condition, *extra)

    def build_standard_field(self, field_name, model_field):
        field_class, kwargs = super().build_standard_field(field_name, model_field)
        model = model_field.model
        if _is_tenant(model) and model_field.name in _per_org_unique_fields(model):
            label = model_field.verbose_name
            kwargs['validators'] = [*kwargs.get('validators', []), UniqueValidator(
                queryset=model._default_manager.all(),
                message=f"{model._meta.verbose_name.capitalize()} with this {label} already exists.",
            )]
        return field_class, kwargs
