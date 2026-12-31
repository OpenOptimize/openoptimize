# OpenOptimize: conventions for coding agents

**Use American English everywhere, for a US audience:** the app, docs, comments,
commits, issues and pull requests. Stored and public names keep their spelling.

OpenOptimize is an open-source (MIT core) SEO content editor: keyword in,
brief built from the ranking pages, draft scored live out of 100, every number
explainable. Read `README.md`, `CONTRIBUTING.md` and `docs/decisions/` before
changing anything.

This file is for any AI coding agent, whichever tool runs it. `CLAUDE.md`
points here so there is one copy.

## Getting started

```bash
npm run setup    # packages, a development database, its tables
npm run check    # everything CI checks; run it before you push
```

`npm run setup` starts Postgres in Docker when no database is running. With
no Docker, set `DATABASE_URL` to a Postgres 17 database first. The dev
container in `.devcontainer/` does all of this for you.

You do not need search keys. The tests never use them, and
`(cd backend && DJANGO_DEBUG=1 uv run python manage.py sample)` adds a sample
brief and draft once the first account exists. Add `--with-account` on a fresh
database to create a development account too. The command prints the email
and the path to its password file under `.cache/`. Never build a brief from a real
keyword to test something unless the issue says to: it spends money.

To run the app, see "Getting set up" in `CONTRIBUTING.md`.

## Picking up an issue

- Take issues labeled `agent-ready`. They say what done looks like, what is
  out of scope and how to check the result. If one of those is missing or
  unclear, ask in the issue and stop.
- Do what the issue asks and no more. Something else you notice goes in a new
  issue, not in the pull request.
- In the pull request, say what you checked and what you did not. A claim that
  something works needs a test, a command or a screen behind it.
- Never merge on your own. Only merge when the maintainer explicitly asks you to.

## Fixed decisions (do not reopen without the maintainer)

- Name is **OpenOptimize**, with a z, everywhere. Use American English
  everywhere, for a US audience (optimization, license, organization). Stored
  and public names keep their spelling, such as the `organisation` model and
  field.
- MIT for everything outside `ee/`. Core never imports from `ee/`.
- Every dependency, font and icon set must be MIT-compatible. No GPL or AGPL
  material. LGPL and MPL-2.0 libraries are allowed only when used unmodified
  as their own installed packages (`docs/decisions/0026`). Check the license
  before adding anything.
- Backend is Django. Frontend is React, Vite, Tailwind, shadcn components and
  Tiptap.
- The brief is built in Python (`backend/engine`). The score is computed by
  one TypeScript implementation (`packages/scorer`). **Never write scoring or
  term-matching logic in Python or in the frontend.** Call the scorer.
- Postgres is the only datastore, including for background jobs. No Redis.
- Everything runs from `docker compose up`.
- Tenant-owned rows carry a workspace ID. Never query around the workspace.
- The score is deterministic. No randomness, clocks, network calls or LLMs in
  the scorer or in term selection. One exception: with a Google key, a brief can
  add words from Google's language data, saved with the brief so a rebuild gives
  the same terms (`docs/decisions/0078`).

## Workflow

- Work from an issue. Branch `<issue-number>-short-name`. Small pull requests,
  one concern each, with `Closes #N`.
- Sign off every commit: `git commit -s`. CI rejects unsigned commits.
- CI must pass before merge. Squash-merge.
- A choice a contributor would have to guess at gets a short record in
  `docs/decisions/` in the same pull request.
- Changes to term selection or scoring bump the builder or scorer version and
  update `docs/methodology/`.

## Never commit

- `.env` or any key. DataForSEO and Firecrawl keys are never printed or logged.
- Anything under `private/` or `.cache/`.
- Term lists, scores or screenshots from other content tools, and anything
  from a client beyond a public keyword. This applies to issues, pull requests
  and commit messages too.

## Spending

Search and page fetches cost money. Every SERP response and page fetch is
cached on disk under `.cache/`. Try a plain fetch first and use Firecrawl only
when that fails. Do not add code paths that bypass the cache.

## Design

The look is "Inset": a dark frame, floating rounded panels, a white writing
page. Tokens live in `frontend/src/styles/`. Build new screens from the
existing tokens and components; do not introduce new colors, fonts or radii.
Later-phase tools (Search Console, rank tracking and so on) stay out of the
menu until they exist.

## Style

- Python: ruff for lint and format, type hints on public functions, pytest.
- TypeScript: strict mode, no `any`, vitest.
- Comments say why, not what. No commented-out code.
- User-facing text is plain and short, in American English for a US audience.
