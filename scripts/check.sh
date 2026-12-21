#!/usr/bin/env bash
# Everything CI checks, in the same order. Run it before you push.
set -euo pipefail

source "$(dirname "${BASH_SOURCE[0]}")/env.sh"
cd "$ROOT"

step() { printf '\ncheck: %s\n' "$1"; }

step "types"
npm run typecheck
step "scorer and frontend tests"
npm test
step "build"
npm run build
step "browser tests"
npm run test:browser --workspace @openoptimize/frontend

cd backend
step "Python lint"
uv run ruff check .
step "Python format"
uv run ruff format --check .
step "migrations are up to date"
uv run python manage.py makemigrations --check --dry-run
step "backend tests"
uv run pytest -q

cd "$ROOT"
step "browser tests against the backend"
npm run test:browser:backend --workspace @openoptimize/frontend

printf '\ncheck: all passed\n'
