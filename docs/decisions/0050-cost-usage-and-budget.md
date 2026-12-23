# 0050: Cost per brief, a Usage screen and an optional monthly budget

**Status:** accepted (2026-12-20)

## Context

Every brief pays for searches and AI answers, and sometimes for a page read
through the paid fallback. Decision 0047 made every paid call report what it
cost, but nothing kept that against the brief or the person, so an owner could
not see where money went or stop a month running away. OpenOptimize is a
professional tool: a budget must never cut work off silently or hide a limit.

## Decision

- **What is counted.** Every call to a paid provider role (`search`,
  `answers`, `page_fallback`) is a `CostRecord`: its kind (search, AI answers,
  pages), provider, US dollars as the provider reported them, and what it was
  for. A cache hit is recorded too, with no cost and marked `cached`, so the
  saving shows. Plain page reads are free and not recorded.
- **How it is recorded.** The engine reports each charge and hit to a meter
  (`engine/meter.py`), a context variable carried into its worker threads. A
  job that can spend money (`build_brief`, `find_pages`, `import_page`) runs
  under a recorder (`usage/record.py`) that writes the records with the job's
  workspace, brief, person and API token. Records are written as the job goes,
  in their own short transaction that takes the workspace row first
  (decision 0040, rule 1), and once more when the job ends, so a job that
  fails still leaves what it spent. A failed build stops waiting for its AI
  answers, but answers already asked for are still paid for: a charge that
  arrives after the job ended writes itself, on a thread of its own. A
  write that fails is logged and kept in memory, but once the job has ended
  nothing tries it again, so a database outage at that moment loses it. A
  workspace deleted mid-job drops them.
- **Kept when things go.** The brief, person and token are plain IDs, not
  foreign keys, with the brief's keyword copied in. Deleting a brief, a
  person or a token keeps the spend. Deleting the workspace removes it, and
  the workspace export includes it (`usage.json`, `budget.json`).
- **Who sees it.** The Usage screen, each brief's cost and the budget are for
  owners. The checks sit behind `usage/access.py`, one function each, so
  per-workspace roles (#195) can let admins see usage by changing one place.
  The public API acts as the token's maker: a brief's `cost` is null unless
  they can see usage, and only an owner's token can go over the budget.
  (Amended by 0051: owners and admins see usage, set the budget and go over
  it; members, viewers and guests do none of these.)
- **The budget.** Off by default: no row, or `usd` null, means no budget. An
  owner sets it in US dollars. Months are calendar months in UTC.
- **When the estimate is shown.** Before work that can spend money starts:
  creating, retrying or rebuilding a brief, finding its pages, a change of
  terms that rebuilds it, and importing a page, in the app and the public API.
  The estimate is the most the work can cost, from fixed figures in
  `usage/budget.py` (a search US$0.02 per keyword, the AI answers US$0.06, a
  fallback page US$0.005 for each page it may read). It ignores the cache, so
  it never says less than the work could cost. If the month's spend plus the
  estimate is over the budget, the request is answered 409 with the standing
  (budget, spent, left, estimate, whether this person can go ahead), and
  nothing starts. Sending it again with `over_budget=true` goes ahead for an
  owner; anyone else gets 403. A budget below what is already spent asks
  before every paid build. A request that asks changes nothing: changing
  terms that would rebuild the brief keeps the old terms until it goes ahead.
- **The edge.** The check is made once, when the work is asked for. A build
  that starts under the budget finishes even if it ends over it; the next one
  asks. Builds already queued are not counted against a new one's check, so
  two started together can both pass and end over the budget. Nothing is ever
  stopped part way.

## Consequences

- Owners can see what each brief and person costs, and spend is never capped
  without someone being asked.
- The estimate is deliberately high. With a warm cache most builds cost far
  less than they were estimated at.
- The fixed figures in `usage/budget.py` need updating when provider prices
  change; they decide only when the question is asked, never what is recorded.
- A tight budget can be passed by builds started at the same moment. That is
  accepted: it is a check to make people think, not a lock.
