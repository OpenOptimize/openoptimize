# 0062: Browser tests against the real backend

**Status:** accepted (2026-12-21). Adds to [0045](0045-browser-layout-tests.md).

## Context

The browser tests answer every `/api` request in the page (decision 0045). That
checks layout, but not that what a form sends is what the backend keeps. The
edit-site form keeps a page title ending found when pages were read only by
sending nothing for it (issue #304), and a mocked API can't show the backend
agrees.

## Decision

- **A second, small set of browser tests runs against the real backend.** They
  live in `frontend/e2e/backend/` as `*.backend.ts`, with their own config
  (`frontend/playwright.backend.config.ts`) and script
  (`npm run test:browser:backend`). The mocked tests stay the default for
  layout; a test goes here only when it is about what the backend keeps.
- **A fresh database every run, never the developer's.** `scripts/e2e-backend.sh`
  drops and makes a database named after `DATABASE_URL`'s with `_e2e` on the
  end, migrates it, seeds it and serves Django on its own port. Vite passes
  `/api` through to it.
- **Seeded through the API where it can be.** The owner is made as
  `create_owner` makes one; the site is made by posting to the API. Only what no
  request can set, such as a title ending found by reading pages, is written
  straight to the database.
- **A password made for the run.** The owner's password is random each run and
  kept under `.cache/` (never committed) for the tests to sign in with.
- **Run by `npm run check` and in CI's backend job**, which already has a
  database. The tests take turns on one database (one worker).

## Consequences

- `npm run check` needs a database it may create other databases on, as the
  backend tests already do.
- These tests are slower to start (a migrated database and two servers), so the
  set stays small.
