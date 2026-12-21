#!/usr/bin/env bash
# The real backend for the browser tests in frontend/e2e/backend (issue #304). Started by
# frontend/playwright.backend.config.ts; not for running by hand.
#
# It never touches the development database: it makes a fresh one beside it, named after it
# with "_e2e" on the end, every time, then seeds an owner and a site through the API and
# serves on E2E_API_PORT. The owner's password is made here, for this run only, and kept under
# .cache/ for the tests to sign in with.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
cd "$ROOT/backend"

: "${E2E_API_PORT:?set by the Playwright config}"
: "${E2E_ORIGIN:?set by the Playwright config}"
export E2E_CREDENTIALS="$ROOT/.cache/e2e-backend/owner.json"

DATABASE_URL="$(uv run --quiet python - <<'PY'
import os
from urllib.parse import urlsplit, urlunsplit

parts = urlsplit(os.environ["DATABASE_URL"])
print(urlunsplit(parts._replace(path=parts.path.rstrip("/") + "_e2e")))
PY
)"
export DATABASE_URL
export DJANGO_DEBUG=1
# The browser reaches the API through Vite's pass-through, from the test server's own origin.
export DJANGO_CSRF_TRUSTED_ORIGINS="$E2E_ORIGIN"

uv run --quiet python - <<'PY'
import os
from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql

parts = urlsplit(os.environ["DATABASE_URL"])
name = unquote(parts.path.lstrip("/"))
assert name.endswith("_e2e"), name
with psycopg.connect(
    host=parts.hostname, port=parts.port, user=unquote(parts.username or ""),
    password=unquote(parts.password or ""), dbname="postgres", autocommit=True,
) as conn:
    conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
    conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
PY

uv run --quiet python manage.py migrate --verbosity 0

uv run --quiet python - <<'PY'
import json
import os
import secrets
from pathlib import Path

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.test import Client  # noqa: E402

from accounts.setup import create_first_owner  # noqa: E402
from sites.models import Site  # noqa: E402

email, password = "owner@example.com", secrets.token_urlsafe(24)
user, workspace = create_first_owner(email, password, "Test Owner", "Test Workspace")

# The site is made through the API, as the form would make it.
client = Client(SERVER_NAME="localhost")
client.force_login(user)
reply = client.post(
    "/api/sites",
    {
        "name": "Example AU",
        "home": "https://example.com/au/",
        "scopes": [{"host": "example.com", "path": "/au/", "kind": "include"}],
        "markets": [{"country": "AU", "language": "en", "is_primary": True}],
        "rate": 2,
    },
    content_type="application/json",
)
assert reply.status_code == 201, reply.content
# The ending reading the pages would have found: only a read sets it, so it is put in here.
Site.objects.filter(id=reply.json()["id"]).update(title_suffix=" | Example", title_suffix_set=False)

path = Path(os.environ["E2E_CREDENTIALS"])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps({"email": email, "password": password}), "utf-8")
path.chmod(0o600)
PY

exec uv run --quiet python manage.py runserver "127.0.0.1:$E2E_API_PORT" --noreload
