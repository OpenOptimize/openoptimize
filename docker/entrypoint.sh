#!/bin/sh
set -e

# Say which image this is, so a local build never runs as a release without a word.
# OPENOPTIMIZE_RELEASE is set only in published images; compose passes the tag it used.
say_which_image() {
  tag="${OPENOPTIMIZE_IMAGE_TAG:-}"
  if [ -n "${OPENOPTIMIZE_RELEASE:-}" ]; then
    echo "OpenOptimize ${OPENOPTIMIZE_RELEASE}, the published image."
  elif [ "$tag" = "dev" ]; then
    echo "OpenOptimize: a local build from source (OPENOPTIMIZE_VERSION=dev)."
  else
    echo "WARNING: this is a local build${tag:+ tagged ${tag}}, not the published OpenOptimize image. For the published image, set OPENOPTIMIZE_VERSION to a release in .env and your shell (or remove it for latest), then run: docker compose pull --policy always, then docker compose up -d --no-build. To build on purpose, set OPENOPTIMIZE_VERSION=dev." >&2
  fi
}

case "$1" in
  web)
    say_which_image
    python manage.py migrate --noinput
    python manage.py normalise_page_cache
    exec gunicorn config.wsgi --config gunicorn.conf.py --bind 0.0.0.0:8000 --workers "${WEB_WORKERS:-3}"
    ;;
  worker)
    say_which_image
    exec python manage.py runworker
    ;;
  *)
    exec "$@"
    ;;
esac
