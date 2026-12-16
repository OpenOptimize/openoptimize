# 0033: Public API, webhooks and an MCP server

**Status:** accepted (2026-12-17)

## Context

Teams want to create briefs, read scores and be told when a brief is ready
from their own scripts, content systems and AI agents, without a person
clicking through the app. That needs a way in that is not a browser session,
a stable shape that will not change under them, and a way to be told when a
build ends. It must keep the rules every other way in follows: one workspace
never sees another's rows, and the score comes from `packages/scorer` alone.

## Decision

- **Access tokens per workspace.** Only an owner makes or revokes them, on
  the **API and webhooks** page. A token is `oo_` and 43 random characters.
  It is shown once; only its SHA-256 hash is kept, with the first few
  characters so people can tell tokens apart. It carries its name, who made
  it and when it was last used (noted at most once a minute). Revoking keeps
  the row and refuses the token from then on. A token acts inside its own
  workspace only and has the same reach as a member there: it can read and
  create briefs, never manage people, tokens or webhooks. When the person who
  made a token is removed from the workspace, their tokens are revoked at
  once: they saw each secret and may still hold a copy. A script that used one
  stops, and the list shows it as revoked so an owner can make a new one.
  Token issuance and membership removal take the same membership lock.
  Changing someone from owner to member leaves their tokens alone.

- **A versioned API at `/api/v1`, apart from the app's own API.** The app's
  routes change whenever the screens do; `/api/v1` changes only by adding
  fields. A breaking change becomes `/api/v2`. It lives in its own Django app
  (`backend/publicapi`) with its own `NinjaAPI`, sends `Authorization: Bearer`
  and needs no CSRF token or cookie. Its OpenAPI description is served at
  `/api/v1/openapi.json` and kept in `docs/api/openapi.json`; a test fails if
  the two drift.

- **The same rules as the app.** Creating a brief takes the same inputs and
  checks, counts against the same in-flight limit and costs the same searches.
  The app and public API reserve a slot under a workspace lock when queuing a
  build, including when a person picks pages for a brief in `choosing`.
  Scoring a draft sends it to the scorer exactly as a save in the editor does,
  as Tiptap JSON or as the scorer's own blocks. Scoring through the API saves
  nothing. No Python counts, matches or scores.

- **Webhooks, signed and retried from the Postgres queue.** An owner adds an
  https address and picks events: `brief.ready`, `brief.failed`,
  `brief.choosing` (and `ping` from **Send test**). The brief code sends a
  `brief_settled` signal when a build or search job ends, however it ended;
  the webhook code turns that into one delivery row and one job per webhook
  of that brief's workspace. Each request carries
  `OpenOptimize-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "t.body">`
  with the webhook's secret. The secret must be kept as written to sign with,
  so it is stored, but shown only when it is made. Any 2xx is delivered.
  Other statuses, connection errors and temporary DNS failures are retried
  after 1 minute, 5 minutes, 30 minutes, 2 hours, 6 hours and 12 hours, seven
  tries in all. The worker locks the delivery while it sends, records the
  result and schedules the next try in one transaction. Duplicate jobs respect
  the delivery's retry time. If the queue gives up on a job, its pending
  delivery fails too unless a newer retry is scheduled. The receiver's body is
  discarded and the whole HTTP exchange has a 10-second deadline after DNS.
  The delivery log keeps the result of each recorded attempt. Redirects are
  not followed. Removing a member or turning off their webhook cancels
  pending deliveries and prevents new ones.

- **No webhooks into private networks by default.** An address must be https,
  and must not resolve to a loopback, private, link-local or other non-public
  address, so a webhook cannot be used to reach the server's own network. An
  install owner with a receiver on the same network sets
  `OPENOPTIMIZE_WEBHOOKS_ALLOW_PRIVATE=1` to allow private addresses and HTTP.
  It is on in development. Each attempt resolves the hostname, checks all
  answers and connects directly to a checked address, keeping the original
  hostname for TLS verification and the Host header (decision 0024).
  A disallowed address or a host that does not exist fails the delivery.
  HTTP client logs omit receiver URLs.

- **An MCP server in `packages/mcp`.** A small TypeScript package that speaks
  MCP over stdio and calls `/api/v1` with a token, so an agent can list,
  create, wait for, read and score briefs. It turns Markdown into the scorer's
  blocks (headings, list items, quotes, images, paragraphs) and leaves the
  scoring to the server. It requires HTTPS, with HTTP available for
  `localhost`, `127.0.0.1` and `[::1]` during development. It does not follow
  redirects.

- **No caps of our own.** OpenOptimize is a professional tool: there is no
  per-token rate plan, quota or credit. What a brief costs is what the search
  provider charges on the install's keys.

## Consequences

- Scripts and agents can do what a member can, without a browser.
- A script stops when the person who made its token leaves. Teams that want
  a script to outlast one person should have an owner who is staying make its
  token.
- `/api/v1` is a promise. Removing or renaming a field in it needs `/api/v2`.
- Webhook receivers must check the signature and timestamp. They deduplicate
  on the signed body's `id` and reject a conflicting
  `OpenOptimize-Delivery` header.
- A lost database copy holds webhook secrets but not tokens. Turning a
  webhook off and adding a new one changes its secret.
