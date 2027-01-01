#!/usr/bin/env bash
# The real backend for the browser tests in frontend/e2e/backend (issue #304). Started by
# frontend/playwright.backend.config.ts; not for running by hand.
#
# It never touches the development database: it makes a fresh one beside it, named after it
# with "_e2e_" and the checkout on the end, every time, then seeds an owner and a site
# through the API and serves on E2E_API_PORT. The owner's password is made here, for this
# run only, and kept under .cache/ for the tests to sign in with.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
cd "$ROOT/backend"

: "${E2E_API_PORT:?set by the Playwright config}"
: "${E2E_ORIGIN:?set by the Playwright config}"
: "${E2E_NAME:?set by the Playwright config}"
export E2E_CREDENTIALS="$ROOT/.cache/e2e-backend/owner.json"

# The development database's address, from the environment or from .env as the backend reads
# it, with the database renamed: "<name>_e2e_<checkout>", so two checkouts never share one.
DATABASE_URL="$(uv run --quiet python - <<'PY'
import os
from urllib.parse import urlsplit, urlunsplit

import config.settings  # noqa: F401 - reads .env into the environment, as the backend does

parts = urlsplit(os.environ["DATABASE_URL"])
name = parts.path.strip("/") or "openoptimize"
print(urlunsplit(parts._replace(path=f"/{name}_{os.environ['E2E_NAME']}")))
PY
)"
export DATABASE_URL
export DJANGO_DEBUG=1
# Nothing here is read from Google.
export OPENOPTIMIZE_SEARCH_UPDATES=0
# Pinned, whatever .env says: the seed asks as localhost, the browser through 127.0.0.1.
export DJANGO_ALLOWED_HOSTS="localhost,127.0.0.1"
# The browser reaches the API through Vite's pass-through, from the test server's own origin.
export DJANGO_CSRF_TRUSTED_ORIGINS="$E2E_ORIGIN"

uv run --quiet python - <<'PY'
import os
import re
from urllib.parse import unquote, urlsplit, urlunsplit

import psycopg
from psycopg import sql

url = os.environ["DATABASE_URL"]
parts = urlsplit(url)
name = unquote(parts.path.lstrip("/"))
# Only ever a database this script names: "<name>_e2e_<checkout>".
assert re.fullmatch(r"e2e_[0-9a-f]{8}", os.environ["E2E_NAME"]), os.environ["E2E_NAME"]
assert name.endswith("_" + os.environ["E2E_NAME"]), name
# Through the server's own maintenance database, with the address's other settings kept.
with psycopg.connect(urlunsplit(parts._replace(path="/postgres")), autocommit=True) as conn:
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
made = create_first_owner(email, password, "Test Owner", "Test Workspace")
assert made is not None, "the fresh database already has an owner"
user, workspace = made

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
Site.objects.in_workspace(workspace).filter(id=reply.json()["id"]).update(
    title_suffix=" | Example", title_suffix_set=False
)

path = Path(os.environ["E2E_CREDENTIALS"])
path.parent.mkdir(parents=True, exist_ok=True)
path.write_text(json.dumps({"email": email, "password": password}), "utf-8")
path.chmod(0o600)
PY

# A brief with a draft in it, for the History test.
uv run --quiet python manage.py sample >/dev/null

exec uv run --quiet python manage.py runserver "127.0.0.1:$E2E_API_PORT" --noreload
