# 0033: Public API, webhooks and an MCP server

**Status:** accepted (2026-12-17); access amended by
[0051](0051-access-per-workspace.md) (2026-12-20)

> Amended by 0051: owners and admins make tokens and webhooks. A token no
> longer has a member's reach; it acts with what its maker can do now, asked on
> every request, so a maker made a viewer reads but changes nothing and one
> who lost the workspace gets 401. A webhook stops when its maker can no
> longer see every brief in the workspace, as for a guest. Removal now
> suspends the membership, which revokes tokens and turns off webhooks as
> deleting it did.

> Added to by [0068](0068-wordpress-publishing.md) (2026-12-22): the API lists
> WordPress connections and sends drafts to them, with two events,
> `publication.sent` and `publication.failed`.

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
  with the webhook's secret. The secret is needed to sign, so it is stored
  and shown only when it is made. (Superseded in part: it is stored sealed, not
  readable; see 0044.) Any 2xx is delivered.
  Other statuses, connection errors and temporary DNS failures are retried
  after 1 minute, 5 minutes, 30 minutes, 2 hours, 6 hours and 12 hours, seven
  tries in all. A host that does not exist may be new and not yet in DNS, so
  it is retried for the first four tries, then fails the delivery. The worker
  locks the delivery to claim an attempt and again to record its result and
  schedule the next try, but not while it sends: turning a webhook off never
  waits for a receiver. Before trying each address the lookup returned, it
  checks again that the webhook is on, the delivery still pending, the
  attempt still its own and the person who made the webhook still has
  access. Each attempt records its owner: the queue job and that job's
  attempt number, matched exactly and only within the delivery's workspace.
  While the owner is still running, duplicate jobs leave the attempt alone;
  a claim whose owner has died counts as an attempt made, and the next job
  sends again at once. A job attempt the queue has already replaced claims
  nothing, and its job row stays locked while it claims, so a worker that
  claims an attempt is always the one that sends it. Jobs also respect the
  delivery's retry time, and never send past the seventh try. Every update
  an attempt makes checks it still owns the delivery. If the queue gives up
  on a job, its pending delivery fails too, unless another job owns it or a
  newer retry is scheduled. The receiver's body
  is discarded, and the lookup and the whole HTTP exchange share a 10-second
  deadline. The delivery log keeps the result of each attempt, including one
  that finished after the webhook was turned off, and one whose worker
  stopped before it recorded an answer: that attempt is listed as
  interrupted when the next job finds its claim, or when the queue gives up. Redirects are not
  followed. Removing a member or turning off their webhook cancels pending
  deliveries and prevents new ones.

- **No webhooks into private networks by default.** An address must be https,
  and must not resolve to a loopback, private, link-local or other non-public
  address, so a webhook cannot be used to reach the server's own network. An
  install owner with a receiver on the same network sets
  `OPENOPTIMIZE_WEBHOOKS_ALLOW_PRIVATE=1` to allow private addresses and HTTP.
  It is on in development. Each attempt resolves the hostname, checks all
  answers and connects directly to a checked address, keeping the original
  hostname for TLS verification and the Host header (decision 0024).
  A disallowed address fails the delivery. HTTP client logs omit receiver
  URLs.
- **Webhooks do not use a proxy.** Deliveries ignore `HTTPS_PROXY` and the
  other proxy settings, because the address check only protects a direct
  connection to the checked address. An install that reaches the internet
  only through a proxy cannot send webhooks. Brief building and the
  page-fetch service still honour the install's proxy settings.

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
- Removing a member revokes their tokens and webhooks, but that signal is
  not the only guard. Every token use and webhook delivery also asks
  `accounts.models.has_access` whether the person who made it is still an
  active account with access to the workspace. It refuses (401, or a failed
  delivery that sends nothing) when not, or when the creator no longer
  exists (only possible from a shell). Import jobs ask the same function, and
  per-workspace access lists replace the test inside it. A refusal is a
  suspension, not a revocation: the token or webhook stays listed as on, a
  webhook's later events fail with "no longer has access" until an owner
  turns it off, and both work again if the person's access returns. A send
  already under way stops before its next address is tried. Its log entry
  says "no longer has access", or "turned off" when the removal also turned
  the webhook off. Import jobs ask about the organisation, not the first
  workspace of the person's oldest membership; the two only differ for
  someone in two organisations.
- Brief builds and page searches record who asked: the signed-in person, or
  the token's creator. When the job runs, before it searches or reads a page,
  it asks `has_access` about that person and fails when they have lost it.
  The job says "You no longer have access to this brief."; the brief, which
  everyone in the workspace reads, says the person who started the build no
  longer has access. A rebuild that fails this way keeps the brief it had. Jobs queued before this record existed carry no one
  and run as they did. The check is made once, before the job spends; a build
  already searching is not stopped partway.
- `/api/v1` is a promise. Removing or renaming a field in it needs `/api/v2`.
- Webhook receivers must check the signature and timestamp. They deduplicate
  on the signed body's `id` and reject a conflicting
  `OpenOptimize-Delivery` header.
- A lost database copy made before decision 0044 holds webhook secrets
  readable; one made after holds them sealed with the link key, and no
  tokens. Without the key it signs nothing. If the link key is lost or
  changed, webhooks have to be made again. Turning a webhook off and adding a
  new one changes its secret.
