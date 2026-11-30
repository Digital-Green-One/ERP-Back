#!/bin/sh
mkdir -p /app/data
python manage.py migrate --noinput
exec "$@"
