# OpenOptimize: conventions for AI coding sessions

OpenOptimize is an open-source (MIT core) SEO content editor: keyword in,
brief built from the ranking pages, draft scored live out of 100, every number
explainable. Read `README.md`, `CONTRIBUTING.md` and `docs/decisions/` before
changing anything.

## Fixed decisions (do not reopen without the maintainer)

- Name is **OpenOptimize**, with a z, everywhere. Prose is Australian English
  (optimisation, licence as a noun), but the product name and code identifiers
  keep the z.
- MIT for everything outside `ee/`. Core never imports from `ee/`.
- Every dependency, font and icon set must be MIT-compatible. No GPL, AGPL or
  share-alike material. Check the licence before adding anything.
- Backend is Django. Frontend is React, Vite, Tailwind, shadcn components and
  Tiptap.
- The brief is built in Python (`backend/engine`). The score is computed by
  one TypeScript implementation (`packages/scorer`). **Never write scoring or
  term-matching logic in Python or in the frontend.** Call the scorer.
- Postgres is the only datastore, including for background jobs. No Redis.
- Everything runs from `docker compose up`.
- Tenant-owned rows carry a workspace ID. Never query around the workspace.
- The score is deterministic. No randomness, clocks, network calls or LLMs in
  the scorer or in term selection.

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
existing tokens and components; do not introduce new colours, fonts or radii.
Later-phase tools (Search Console, rank tracking and so on) stay out of the
menu until they exist.

## Style

- Python: ruff for lint and format, type hints on public functions, pytest.
- TypeScript: strict mode, no `any`, vitest.
- Comments say why, not what. No commented-out code.
- User-facing text is plain and short, in Australian English.
