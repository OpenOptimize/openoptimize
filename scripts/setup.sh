#!/usr/bin/env bash
# Get a fresh clone ready to work on: dependencies, a development database
# and its tables. Safe to run again.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
cd "$ROOT"

need() {
  command -v "$1" >/dev/null 2>&1 || { echo "setup: $1 is not installed. $2" >&2; exit 1; }
}
need node "Install Node 22.18 or later."
need npm "It comes with Node."
need uv "See https://docs.astral.sh/uv/ to install it."

echo "setup: installing JavaScript packages"
npm ci --no-audit --no-fund

echo "setup: installing the browser the layout tests run in"
# On Linux, the browser also needs system libraries: run
# 'npm exec --workspace @openoptimize/frontend -- playwright install-deps chromium-headless-shell' once, as root.
npm exec --workspace @openoptimize/frontend -- playwright install --only-shell chromium

echo "setup: installing Python packages"
(cd backend && uv sync --frozen)

if ! database_answers; then
  if [ "${DATABASE_URL:-}" != "$DEV_DB_URL" ]; then
    echo "setup: no database answers at DATABASE_URL. Start it, then run this again." >&2
    exit 1
  fi
  if ! command -v docker >/dev/null 2>&1; then
    echo "setup: no database is running and Docker is not installed." >&2
    echo "       Set DATABASE_URL to a Postgres 17 database, then run this again." >&2
    exit 1
  fi
  echo "setup: starting a development database (container openoptimize-dev-pg)"
  docker start openoptimize-dev-pg >/dev/null 2>&1 || docker run -d --name openoptimize-dev-pg \
    -p "127.0.0.1:${DEV_DB_PORT}:5432" \
    -e POSTGRES_USER=openoptimize -e POSTGRES_PASSWORD=openoptimize \
    -e POSTGRES_DB=openoptimize public.ecr.aws/docker/library/postgres:17-alpine >/dev/null
  for _ in $(seq 1 30); do
    database_answers && break
    sleep 1
  done
  database_answers || { echo "setup: the database did not come up." >&2; exit 1; }
fi

echo "setup: creating tables"
(cd backend && uv run python manage.py migrate --no-input)
(cd backend && uv run python manage.py normalise_page_cache)

echo "setup: done. Run 'npm run check' to check your work."
