# 0031: Shared links: revocation, sidebar origins and request limits

**Status:** accepted (2026-12-16). Supersedes the "Shared links have no limit"
point of [0014](0014-sign-in-attempt-limit.md) and the origin list in the
"Targeted CORS" point of [0028](0028-google-docs-addon.md).

## Context

A share link is the only credential a writer holds, and `SECURITY.md`
promises that a revoked link stops at once. Three gaps were found in a
review of the routes under `/api/shared/`:

- A save or image upload checked the link, then wrote in a later
  transaction. A request that passed the check could still land after the
  owner had been told the link was ended.
- The Google Docs sidebar's CORS rule accepted any one-label host under
  `googleusercontent.com` or `usercontent.google.com`. Those hosts serve
  many people's content, not only Apps Script sidebars.
- Nothing limited how often a link, or an address, could call the shared
  routes. Each save of a ready brief runs the scorer in a Node process while
  holding the draft's lock, so a link holder could tie up web workers.

## Decision

- **A write holds the link.** Saving a draft and storing an image both lock
  the share link's row (`SELECT ... FOR UPDATE`) inside the transaction that
  writes, and check again there that it is not revoked and can still edit.
  Revoking updates the same row, so it waits for a write already holding the
  link, and any write that starts later sees the revoke. When the owner's
  revoke answers, nothing earlier can still land. The link is locked before
  the draft, always in that order, so the two locks cannot deadlock. Reads
  are not locked: a read that races a revoke shows what the owner had shared
  until that moment and changes nothing.
- **Only the Apps Script sandbox origin by default.** An HtmlService sidebar
  runs at `https://n-<script id>-<digit>lu-script.googleusercontent.com`. The
  default rule matches that shape and nothing else under Google's hosts.
  `OPENOPTIMIZE_ADDON_APPS_SCRIPT=false` turns the pattern off, leaving only
  the exact origins in `OPENOPTIMIZE_ADDON_ORIGINS`.
- **Why the pattern stays on by default.** Until the add-on is published,
  each Google Doc holds its own copy of the script, set up by whoever writes
  in it, and each copy has its own sandbox origin. Most writers hold a share
  link and cannot change the install's settings, so exact origins by default
  would mean the owner adding one origin for every document before anyone
  could connect. Once the add-on is published there is one script, and this
  default should change to its origin alone.
- **Google's sandbox is a shared trust boundary.** Every Apps Script
  sidebar, ours or anyone's, is served from a host of that shape. An allowed
  origin proves only that a request comes from some Apps Script sidebar. That
  is acceptable because the token in the request is still the credential,
  responses never allow credentials, and authenticated routes never answer
  cross-origin. An install that wants more pins its own sidebars' exact
  origins.
- **Private-network access is opt-in.** `OPENOPTIMIZE_ADDON_PRIVATE_NETWORK`
  is off by default. When on, an allowed preflight that asks for it gets
  `Access-Control-Allow-Private-Network: true`, and the preflight varies on
  that request header so a cache cannot reuse one answer for the other. The
  setting controls only that header. It does not stop a browser reaching an
  install on a private network: Chrome has replaced the preflight with a
  permission prompt for the page, so whether the sidebar can reach a local
  install also depends on the browser.
- **Request limits in Postgres.** `briefs.SharedRequestCount` keeps one row
  per key per 60-second window, bumped with a single
  `INSERT ... ON CONFLICT DO UPDATE ... RETURNING`, so every worker sees one
  count and a burst sent at once cannot slip past. Two kinds of count:

  - **Per link.** Every request with a working link counts against that
    link, by kind. Reads, saves and image uploads have separate budgets, so a
    writer who reloads often can still save. Only the link's own row is read
    before the count; a refused request never reads the brief or the draft.
  - **Per address, for links that do not work.** A request whose token is
    unknown or revoked counts against its address. Requests with a working
    link never count here, so one person at a shared office address who
    keeps using an old link cannot stop the others there. Tokens hold 192
    random bits, so this budget limits load, not guessing.

  | per minute         | default |
  | ------------------ | ------: |
  | reads per link     |     120 |
  | saves per link     |     120 |
  | uploads per link   |      30 |
  | misses per address |      60 |

  The editor saves about a second after typing stops, one save at a time,
  so one tab makes at most about 50 saves a minute; two tabs on one link fit.
  Everyone writing through one link shares its budget: the link is one
  credential, and an owner who wants separate budgets makes separate links.
  A save that is refused later, for example because the draft changed
  elsewhere, has still used one of the link's requests.
- **Addresses behind a proxy.** The address is worked out as for sign-in
  (0014). `X-Forwarded-For` is read only when `OPENOPTIMIZE_TRUSTED_PROXIES`
  is set and the request came from a network in
  `OPENOPTIMIZE_TRUSTED_PROXY_NETWORKS` (by default loopback, private ranges
  and Docker's networks). A request sent straight to the app's published
  port from the internet, past the proxy, is counted by its own address. Only
  the nearest proxy is checked; with more than one, the install declares how
  many and is trusted on that. Installs behind a proxy should also keep the
  app's port published on `127.0.0.1` only, which is the default for
  `OPENOPTIMIZE_BIND`.
- **What the writer sees.** `429` with `Retry-After` and a plain message,
  such as "Too many changes through this link. Try again in 20 seconds." The
  web editor already retries a failed save after five seconds; the sidebar
  shows the message.
- **Every limit is an environment setting** (`OPENOPTIMIZE_SHARED_*`, listed
  in `.env.example`); 0 turns one off. Old windows are deleted whenever a key
  starts a new one. No scheduled job.
- **One image upload to a brief at a time checks its quota.** The quota
  check and the insert run under a transaction-scoped advisory lock on the
  brief, so two uploads through different links, or a link and a member,
  cannot both read the old total and both land.

## Consequences

- Each shared request makes one or two small writes. That is the cost of a
  limit every worker agrees on without Redis. Load under many distinct keys
  has not been measured.
- A fixed window lets up to twice a limit through across the boundary
  between two windows. The limits are there to stop abuse, not to meter use,
  so that is acceptable.
- Someone who holds a working link can use up that link's budget and make
  the others writing through it wait up to a minute. Ending the link and
  making new ones stops that.
- One person may hold many working links and use each up to its own budget.
  Links are made only by workspace members, so that is bounded by what the
  workspace hands out.
- A revoke may wait for a save already scoring, which is a second or two at
  most.
- Any Apps Script sidebar may call the shared routes with a valid token
  until the install pins exact origins. See above for why.
