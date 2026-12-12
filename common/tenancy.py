"""
Which organization the code is working for, and the base model that keeps every organization's data apart.

Every business table has an `organization` column (TenantModel). The current organization lives in a
context variable, set for each request by apps.core.organizations.middleware from the login token:

    Product.objects.all()            # only the current organization's products
    Product.objects.create(...)      # saved in the current organization

Outside a request (management commands, the shell, tests) nothing is filtered until an organization
is chosen:

    with use_organization(org):
        ...

Requests fail closed: an API call without a valid organization sees no rows and cannot save any.
"""
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

from django.db import models
from django.db.models.sql import Query

# The organization that existing data was moved into when multi-tenancy arrived (made by a migration).
DEFAULT_ORGANIZATION_ID = uuid.UUID('00000000-0000-0000-0000-000000000001')


class NoOrganization(Exception):
    """Saving a record with no organization chosen."""


@dataclass
class _Scope:
    organization_id: uuid.UUID | None = None
    strict: bool = False                         # True in requests: no organization means no data
    cache: dict = field(default_factory=dict)    # the Organization row, read once


_scope = ContextVar('tenant_scope', default=_Scope())


def _as_id(organization):
    if organization is None:
        return None
    if isinstance(organization, uuid.UUID):
        return organization
    if isinstance(organization, str):
        return uuid.UUID(organization)
    return organization.pk


def current_organization_id():
    """The id of the organization being worked for, or None. Also the default of every `organization` column."""
    return _scope.get().organization_id


def current_organization():
    """The Organization row being worked for (read once per scope), or None."""
    scope = _scope.get()
    if scope.organization_id is None:
        return None
    if 'organization' not in scope.cache:
        from apps.core.organizations.models import Organization
        scope.cache['organization'] = Organization.objects.filter(pk=scope.organization_id).first()
    return scope.cache['organization']


def activate(organization, strict=True):
    """Start working for `organization` (a row, an id or None). Returns a token for deactivate()."""
    scope = _Scope(_as_id(organization), strict)
    if organization is not None and not isinstance(organization, (uuid.UUID, str)):
        scope.cache['organization'] = organization
    return _scope.set(scope)


def deactivate(token):
    _scope.reset(token)


@contextmanager
def use_organization(organization):
    """Work for one organization: queries are filtered to it and new rows belong to it."""
    if organization is None:
        raise NoOrganization('use_organization() needs an organization.')
    token = activate(organization)
    try:
        yield
    finally:
        deactivate(token)


@contextmanager
def all_organizations():
    """Platform work across every organization: nothing is filtered (and nothing can be saved without one)."""
    token = activate(None, strict=False)
    try:
        yield
    finally:
        deactivate(token)


class TenantQuery(Query):
    """
    Adds "this organization only" when the SQL is made, for the organization of that moment.

    Done at compile time, not when the queryset is built: querysets are often built once and kept
    (`queryset = Product.objects.all()` on a view class, made whenever the code is first imported —
    possibly during some organization's request) and then used for every organization. Subqueries
    are compiled the same way, so they are filtered too.
    """
    tenant_applied = False

    def _starts_from_own_table(self):
        """False for the subqueries Django builds itself (e.g. for exclude() across a relation), which start
        from another table and are tied to an outer query that is already filtered."""
        if not self.alias_map:
            return True
        alias, join = next(iter(self.alias_map.items()))
        return join.table_name == self.model._meta.db_table and self.alias_refcount.get(alias, 0) > 0

    def get_compiler(self, using=None, connection=None, elide_empty=True):
        scope = _scope.get()
        if (not self.tenant_applied and not self.combinator and self._starts_from_own_table()
                and (scope.organization_id is not None or scope.strict)):
            query = self.clone()
            query.tenant_applied = True
            if scope.organization_id is not None:
                query.add_q(models.Q(organization_id=scope.organization_id))
            else:
                query.set_empty()
            return query.get_compiler(using, connection, elide_empty)
        return super().get_compiler(using, connection, elide_empty)


class TenantQuerySet(models.QuerySet):
    """Querysets of TenantQuery: always the current organization's rows (see TenantQuery)."""

    def __init__(self, model=None, query=None, using=None, hints=None):
        super().__init__(model, query if query is not None else TenantQuery(model), using, hints)

    def _scoped(self):
        """The same rows, filtered right now: for UPDATE / DELETE, whose SQL is not made by TenantQuery."""
        scope = _scope.get()
        if scope.organization_id is not None:
            return self.filter(organization_id=scope.organization_id)
        return self.none() if scope.strict else self

    def update(self, **kwargs):
        return super(TenantQuerySet, self._scoped()).update(**kwargs)

    update.alters_data = True

    def _update(self, values):
        return super(TenantQuerySet, self._scoped())._update(values)

    _update.alters_data = True

    def delete(self):
        return super(TenantQuerySet, self._scoped()).delete()

    delete.alters_data = True

    def _raw_delete(self, using):
        return super(TenantQuerySet, self._scoped())._raw_delete(using)


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    """Only the current organization's rows. In a request with no organization: none at all."""


class TenantMixin(models.Model):
    """An `organization` column, filled from the current organization, and a manager filtered by it."""
    organization = models.ForeignKey(
        'organizations.Organization', on_delete=models.PROTECT, editable=False, related_name='+',
        default=current_organization_id,
    )

    objects = TenantManager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.organization_id is None:
            raise NoOrganization(f"{type(self).__name__} needs an organization: none is chosen.")
        current = current_organization_id()
        if current is not None and self.organization_id != current:
            raise NoOrganization(f"{type(self).__name__} belongs to another organization.")
        super().save(*args, **kwargs)


class OptionalTenantMixin(models.Model):
    """For logs: the organization the row happened in, if any (a failed sign-in belongs to none)."""
    organization = models.ForeignKey(
        'organizations.Organization', on_delete=models.CASCADE, null=True, blank=True, editable=False, related_name='+',
        default=current_organization_id,
    )

    objects = TenantManager()

    class Meta:
        abstract = True
