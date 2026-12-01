from django.db import migrations


class Migration(migrations.Migration):
    """
    Due collection used to be an app of its own with two tables (collections and the daily closing report).
    A collection is now the payments that share one slip number, and the code lives in the sales app, so a
    database made before that has two tables nobody uses. Fresh databases never had them (IF EXISTS).
    The payments of old collections are kept.
    """

    dependencies = [
        ('sales', '0001_initial'),
    ]

    operations = [
        migrations.RunSQL('DROP TABLE IF EXISTS collection_dailyclosing', migrations.RunSQL.noop),
        migrations.RunSQL('DROP TABLE IF EXISTS collection_dailycollection', migrations.RunSQL.noop),
    ]
