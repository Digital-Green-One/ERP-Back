from django.apps import AppConfig


class TenancyConfig(AppConfig):
    name = 'apps.core.organizations'
    label = 'tenancy'   # kept: tables and migrations use it
    verbose_name = 'Organizations'
