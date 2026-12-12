#!/bin/sh
set -e

case "$1" in
  web)
    python manage.py migrate --noinput
    exec gunicorn config.wsgi --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-3}" --access-logfile -
    ;;
  worker)
    exec python manage.py runworker
    ;;
  *)
    exec "$@"
    ;;
esac
