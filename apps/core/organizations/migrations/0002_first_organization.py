"""
A fresh installation starts with one company ("My company"). Tests, `install_starter` and `seed_all` work in it;
a platform admin adds the other companies of the group from the API / admin.
"""
from django.db import migrations

from common.tenancy import DEFAULT_ORGANIZATION_ID


def forwards(apps, schema_editor):
    Organization = apps.get_model('organizations', 'Organization')
    Organization.objects.get_or_create(id=DEFAULT_ORGANIZATION_ID, defaults={'name': 'My company', 'slug': 'main'})


def backwards(apps, schema_editor):
    apps.get_model('organizations', 'Organization').objects.filter(id=DEFAULT_ORGANIZATION_ID).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('organizations', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(forwards, backwards),
    ]
