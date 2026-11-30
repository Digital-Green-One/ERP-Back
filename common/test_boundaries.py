"""Service boundaries (common/boundaries.py): nothing new may reach across them; known debt may only shrink."""
import ast
from pathlib import Path

from django.apps import apps
from django.test import SimpleTestCase

from common.boundaries import ALLOWED, KNOWN_FK_DEBT, KNOWN_IMPORT_DEBT, SERVICES, service_of

ROOT = Path(__file__).resolve().parent.parent


def import_violations():
    found = set()
    for path in (ROOT / 'apps').rglob('*.py'):
        relative = path.relative_to(ROOT)
        if 'migrations' in relative.parts or 'management' in relative.parts or path.name.startswith('test'):   # integration tests may span services
            continue
        me = service_of('.'.join(relative.with_suffix('').parts))
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                modules = [node.module]
            elif isinstance(node, ast.Import):
                modules = [a.name for a in node.names]
            else:
                continue
            for module in modules:
                other = service_of(module)
                if other not in (None, 'common', me) and other not in ALLOWED[me]:
                    found.add((relative.as_posix(), module))
    return found


def foreign_key_violations():
    found = set()
    for model in apps.get_models():
        me = service_of(model._meta.app_config.name)
        if me in (None, 'common'):
            continue
        for field in model._meta.get_fields():
            if not (field.is_relation and field.concrete and field.related_model):
                continue
            other = service_of(field.related_model._meta.app_config.name)
            if other not in (None, 'common', me) and other not in ALLOWED[me]:
                found.add(f"{model._meta.app_label}.{model.__name__}.{field.name}")
    return found


class BoundaryTests(SimpleTestCase):

    def test_every_app_belongs_to_a_service(self):
        for config in apps.get_app_configs():
            if config.name.startswith('apps.'):
                self.assertIn(service_of(config.name), SERVICES, config.name)

    def test_no_new_imports_across_services(self):
        found = import_violations()
        self.assertEqual(sorted(found - KNOWN_IMPORT_DEBT), [],
                         'A service reached into one it may not depend on (see common/boundaries.py). '
                         'Use its REST API, a domain event (common/events.py) or the module registry instead.')

    def test_fixed_import_debt_is_removed_from_the_list(self):
        self.assertEqual(sorted(KNOWN_IMPORT_DEBT - import_violations()), [],
                         'Fixed: delete these lines from KNOWN_IMPORT_DEBT in common/boundaries.py.')

    def test_no_new_foreign_keys_across_services(self):
        found = foreign_key_violations()
        self.assertEqual(sorted(found - KNOWN_FK_DEBT), [],
                         'A model points at a table of a service it may not depend on. Keep a plain id / reference '
                         'number instead of a ForeignKey, or react to an event.')

    def test_fixed_foreign_key_debt_is_removed_from_the_list(self):
        self.assertEqual(sorted(KNOWN_FK_DEBT - foreign_key_violations()), [],
                         'Fixed: delete these lines from KNOWN_FK_DEBT in common/boundaries.py.')

    def test_every_registered_module_has_a_service(self):
        from apps.core.system import registry
        for key, module in registry.modules().items():
            self.assertIn(module.service, SERVICES, key)
