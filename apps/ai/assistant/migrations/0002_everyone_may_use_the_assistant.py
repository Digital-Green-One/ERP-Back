from django.db import migrations

CODES = ['assistant.chat.view', 'assistant.chat.create', 'assistant.chat.delete']


def grant(apps, schema_editor):
    """Existing companies already have their 'Everyone' group, which seed_access leaves alone: give it the assistant's
    permissions once, as the starter groups of a new company have them. (A company that later removes them keeps that.)"""
    AccessGroup = apps.get_model('accounts', 'AccessGroup')
    for group in AccessGroup.objects.filter(for_everyone=True):
        missing = [c for c in CODES if c not in group.permissions]
        if missing:
            group.permissions = sorted({*group.permissions, *missing})
            group.save(update_fields=['permissions'])


class Migration(migrations.Migration):

    dependencies = [
        ('assistant', '0001_initial'),
        ('accounts', '0002_initial'),
    ]

    operations = [migrations.RunPython(grant, migrations.RunPython.noop)]
