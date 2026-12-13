"""
Module registry: what each app contributes to the ERP.

Every app describes itself in its own `manifest.py`, loaded once at start-up:
- the **module**: name, domain, which modules it needs, whether it can be turned off
- its optional **features**: on/off switches with settings, for behaviour inside a module
- the **reports** it owns
- its **permission entities**: the things access is granted on (e.g. 'sales.orders'); the actions
  of each come from the API views that name it (`permission_entity = 'sales.orders'`), see access.py

Nothing here touches the database. Whether a module or feature is on lives in services.py.

    # apps/commerce/sales/manifest.py
    from apps.core.system.registry import Module, Feature, register

    register(
        Module('sales', 'Sales', domain='commerce', depends=('products',)),
        Feature('sales.auto_customer_due', 'Credit for new customers', default=False),
    )

One app is one module, named by its label. A small module can instead be a **part** of a bigger app
(`Module('treasury', ..., app='finance', depends=('finance',))`): its code lives in that app, but it keeps
its own on/off switch, features and permission entities. Its views are recognised by the entity they name
(`permission_entity = 'treasury.balances'`), see `part_for_view`.
"""
from dataclasses import dataclass, field

from django.apps import apps
from django.core.exceptions import ImproperlyConfigured
from django.utils.module_loading import autodiscover_modules, import_string

from common.boundaries import ALLOWED, service_of_module

DOMAINS = {
    'core': 'Core platform',
    'scm': 'Supply chain',
    'commerce': 'Commerce',
    'finance': 'Finance',
    'people': 'People',
    'reporting': 'Reporting',
    'ai': 'AI',
}


# The four sections of the Reports page. A report is listed where its data comes from (its module's
# domain); a report can say otherwise with Report(..., section='accounting').
REPORT_SECTIONS = {
    'scm': 'Supply chain',
    'sales': 'Sales',
    'accounting': 'Accounting',
    'hrm': 'HR & payroll',
}
DOMAIN_SECTIONS = {'scm': 'scm', 'commerce': 'sales', 'finance': 'accounting', 'people': 'hrm',
                   'reporting': 'scm', 'ai': 'scm', 'core': 'scm'}


@dataclass(frozen=True)
class Module:
    key: str                    # the app label, e.g. 'sales'
    name: str
    domain: str
    description: str = ''
    depends: tuple = ()         # modules that must be on for this one to be on
    required: bool = False      # can never be turned off
    app: str = ''               # set when this module is a part of another app: that app's label (it must also be in `depends`)

    @property
    def app_label(self):
        """The label of the app whose code this module is made of."""
        return self.app or self.key

    @property
    def service(self):
        """The service (auth / finance / hrm / scm / reporting) this module belongs to: see common/boundaries.py."""
        return service_of_module(self.key, self.domain)


@dataclass(frozen=True)
class Feature:
    key: str                    # '<module>.<feature>', e.g. 'sales.auto_customer_due'
    name: str
    description: str = ''
    default: object = True      # on/off when nobody has changed it; may be a callable (read at use time)
    config: dict = field(default_factory=dict)  # default settings; values may be callables
    requires: tuple = ()        # other modules that must be on for this feature to work

    @property
    def module(self):
        return self.key.split('.', 1)[0]


@dataclass(frozen=True)
class Report:
    slug: str                   # 'sales' → /admin/reports/sales/
    title: str
    module: str                 # the module that owns the data; report hidden when it is off
    view: str                   # dotted path of the API view
    url_name: str               # name of the API route, for the catalog
    filters: tuple = ()
    group_by: tuple = ()
    description: str = ''
    section: str = ''           # 'scm' / 'sales' / 'accounting' / 'hrm'; empty = from the module's domain


def report_section(report):
    """The Reports-page section this report is listed in."""
    return report.section or DOMAIN_SECTIONS[_modules[report.module].domain]


@dataclass(frozen=True)
class Entity:
    key: str                    # '<module>.<thing>', e.g. 'sales.orders'; permission codes are '<key>.<action>'
    name: str                   # 'Sales orders'
    description: str = ''
    # actions that are not an API route (a rule inside a service), e.g. {'approve': 'Approve discounts'}
    actions: dict = field(default_factory=dict)
    # who gets those extra actions in the default groups: {'supervisor': ('approve',)}
    defaults: dict = field(default_factory=dict)

    @property
    def module(self):
        return self.key.split('.', 1)[0]


_modules: dict = {}
_features: dict = {}
_reports: dict = {}
_report_by_view: dict = {}
_entities: dict = {}


def register(*items):
    for item in items:
        if isinstance(item, Module):
            target, key = _modules, item.key
        elif isinstance(item, Feature):
            target, key = _features, item.key
        elif isinstance(item, Report):
            target, key = _reports, item.slug
        elif isinstance(item, Entity):
            target, key = _entities, item.key
        else:
            raise ImproperlyConfigured(f"Cannot register {item!r}")
        if key in target:
            raise ImproperlyConfigured(f"{type(item).__name__} '{key}' is registered twice.")
        target[key] = item
        if isinstance(item, Report):
            _report_by_view[item.view] = item


def modules():
    return dict(_modules)


def features():
    return dict(_features)


def reports():
    return dict(_reports)


def entities():
    return dict(_entities)


def get_entity(key):
    return _entities.get(key)


def get_module(key):
    return _modules.get(key)


def get_feature(key):
    try:
        return _features[key]
    except KeyError:
        raise LookupError(f"Unknown feature '{key}': declare it in its module's manifest.py") from None


def report_for_view(dotted_path):
    return _report_by_view.get(dotted_path)


def part_for_view(app_label, entity):
    """The part (a module living inside app `app_label`) that a view of that app belongs to, from the permission
    entity it names ('treasury.balances' → treasury); None when the view belongs to the app's own module."""
    module = _modules.get(entity.split('.', 1)[0]) if entity else None
    return module if module is not None and module.app == app_label else None


def dependents(key):
    """Modules that need `key` directly."""
    return [m.key for m in _modules.values() if key in m.depends]


def load():
    """Import every app's manifest.py, then check that the declarations fit together."""
    autodiscover_modules('manifest')
    validate()


def validate():
    project_labels = {c.label for c in apps.get_app_configs() if c.name.startswith('apps.')}
    missing = project_labels - set(_modules)
    if missing:
        raise ImproperlyConfigured(f"Apps without a module in manifest.py: {', '.join(sorted(missing))}")

    for m in _modules.values():
        if m.app:
            if m.app not in _modules or m.app not in project_labels:
                raise ImproperlyConfigured(f"Module '{m.key}' is a part of '{m.app}', which is not an installed app "
                                           f"with a module of its own.")
            if m.app not in m.depends:
                raise ImproperlyConfigured(f"Module '{m.key}' is a part of '{m.app}': it must depend on it, so it "
                                           f"cannot be on while '{m.app}' is off.")
        elif m.key not in project_labels:
            raise ImproperlyConfigured(f"Module '{m.key}' is not the label of an installed app.")
        if m.domain not in DOMAINS:
            raise ImproperlyConfigured(f"Module '{m.key}': unknown domain '{m.domain}'.")
        for dep in m.depends:
            if dep not in _modules:
                raise ImproperlyConfigured(f"Module '{m.key}' depends on unknown module '{dep}'.")
            if m.required and not _modules[dep].required:
                raise ImproperlyConfigured(f"Required module '{m.key}' cannot depend on optional '{dep}'.")
            other = _modules[dep].service
            if other != m.service and other not in ALLOWED[m.service]:
                raise ImproperlyConfigured(f"Module '{m.key}' ({m.service}) cannot depend on '{dep}' ({other}): "
                                           f"see common/boundaries.py.")
    _check_no_cycles()

    for f in _features.values():
        if f.module not in _modules:
            raise ImproperlyConfigured(f"Feature '{f.key}' belongs to unknown module '{f.module}'.")
        for dep in f.requires:
            if dep not in _modules:
                raise ImproperlyConfigured(f"Feature '{f.key}' requires unknown module '{dep}'.")

    for r in _reports.values():
        if r.module not in _modules:
            raise ImproperlyConfigured(f"Report '{r.slug}' belongs to unknown module '{r.module}'.")
        if r.section and r.section not in REPORT_SECTIONS:
            raise ImproperlyConfigured(f"Report '{r.slug}': unknown section '{r.section}' "
                                       f"(one of {', '.join(REPORT_SECTIONS)}).")
        view = import_string(r.view)   # fail at start-up, not when someone opens the report
        # Also find it by where the class really lives (views/ packages re-export their classes).
        _report_by_view[f"{view.__module__}.{view.__qualname__}"] = r

    for e in _entities.values():
        if e.module not in _modules:
            raise ImproperlyConfigured(f"Entity '{e.key}' belongs to unknown module '{e.module}'.")
        for role, actions in e.defaults.items():
            unknown = set(actions) - set(e.actions)
            if unknown:
                raise ImproperlyConfigured(f"Entity '{e.key}': default for '{role}' names unknown actions {unknown}.")


def _check_no_cycles():
    done, path = set(), []

    def visit(key):
        if key in path:
            raise ImproperlyConfigured(f"Module dependency cycle: {' → '.join(path + [key])}")
        if key in done:
            return
        path.append(key)
        for dep in _modules[key].depends:
            visit(dep)
        path.pop()
        done.add(key)

    for key in _modules:
        visit(key)
