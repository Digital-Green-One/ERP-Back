from django.db import migrations


class Migration(migrations.Migration):
    """
    The collection app no longer has tables: a collection is now the payments that share one slip number
    (their `reference`), and the daily closing report is gone. The payments of old collections are kept.
    """

    dependencies = [
        ('collection', '0002_initial'),
    ]

    operations = [
        migrations.DeleteModel(name='DailyClosing'),
        migrations.DeleteModel(name='DailyCollection'),
    ]
