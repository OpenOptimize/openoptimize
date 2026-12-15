#!/bin/sh
set -e

case "$1" in
  web)
    python manage.py migrate --noinput
    exec gunicorn config.wsgi --config gunicorn.conf.py --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-3}"
    ;;
  worker)
    exec python manage.py runworker
    ;;
  *)
    exec "$@"
    ;;
esac
