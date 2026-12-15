# Sourced by the other scripts. Fills in development defaults without
# overriding anything already set in the environment or in .env.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEV_DB_PORT=54329
DEV_DB_URL="postgres://openoptimize:openoptimize@127.0.0.1:${DEV_DB_PORT}/openoptimize"

in_env_file() {
  [ -f "$ROOT/.env" ] && grep -q "^$1=." "$ROOT/.env"
}

# The backend reads .env itself, so a value set there is left alone.
if [ -z "${DATABASE_URL:-}" ] && ! in_env_file DATABASE_URL; then
  export DATABASE_URL="$DEV_DB_URL"
fi
if [ -z "${DJANGO_DEBUG:-}" ] && ! in_env_file DJANGO_DEBUG; then
  export DJANGO_DEBUG=1
fi

database_answers() {
  (cd "$ROOT/backend" && DJANGO_SETTINGS_MODULE=config.settings uv run --quiet python - <<'PY'
import sys

import django

django.setup()
from django.db import connection

try:
    connection.ensure_connection()
except Exception:
    sys.exit(1)
PY
  ) >/dev/null 2>&1
}
