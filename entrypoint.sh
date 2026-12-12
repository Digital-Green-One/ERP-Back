#!/bin/sh
mkdir -p /app/data
# one-time and safe to repeat: moves a database from the old app labels (accounts, tenancy) to identity / organizations
python manage.py relabel_core_apps
python manage.py migrate --noinput
exec "$@"
