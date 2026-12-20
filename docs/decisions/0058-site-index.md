# 0058: Reading and profiling a site's pages

**Status:** accepted (2026-12-21). Builds on [0053](0053-sites-scopes-and-markets.md); pays as [0050](0050-cost-and-budget.md) says, reads as [0034](0034-import-published-pages.md) does, and adds a row to the lock order of [0038](0038-workspace-score-split.md) and [0040](0040-export-and-delete-a-workspace.md).

## Context

Internal link suggestions need to know what each page of a site is about, and
the audits that come later need its text and its links. Finding a site's pages
(0053) only lists addresses. Reading every page of a large site takes an hour or
more, some pages are turned away by bot protection, and a worker can be stopped
part way through.

## Decision

- **A job of its own, on a thread of its own.** `index_site` runs on a worker
  thread kept for long jobs (`--site-threads`, default 1), and the main thread
  leaves those jobs to it, so a brief build never waits behind a site. With no
  site thread, the main thread runs them.
- **One page, one transaction.** Each page is read outside any transaction and
  written in a short one. The run's start time is kept on the site; a run that
  was stopped and is picked up again skips every page read since then. A page
  whose payment was cut off is not paid for twice, because it goes through the
  builder's payment record (24 hours, and in-flight payments wait on the lock).
- **Plain first, and only what changed.** Every read is a plain request to a
  checked public address, as imports are (0034), sending the last `ETag` and
  `Last-Modified`. A `304` keeps everything as it was.
- **Paid only when turned away or failed.** The paid fallback reads a page only
  when the plain read was refused (`401`, `403`, `429`), failed (`5xx`, no
  answer, too large) or could not be decoded. Never for a `404` or `410`, or for
  something that is not HTML. Charges go through the usage recorder as any job's
  do (0050), and the run's own total is kept on the site.
- **The budget is asked once, at the start**, with the most the run could cost:
  every listed page paid for, the same figure the site shows. Nothing is
  stopped part way (0050).
- **Redirects and canonicals never make a second page.** If a page leads to an
  address inside the site that no page has, that address becomes the page's
  own and the old one an alias (`redirect` or `variant`). If another page
  already has it, this page's addresses become that page's aliases and this page
  is kept, marked. An address outside the site only marks the page.
- **Marked pages are kept, without a profile**: `noindex` (meta tag or
  `X-Robots-Tag`, for every bot or ours), not `200`, canonical elsewhere,
  redirected elsewhere, kept out by `robots.txt`, refused, or failed.
- **Every link on the page is kept**, navigation included, with its anchor text,
  whether it stays inside the site, and `nofollow`, up to 2,000 a page. The
  audits need the navigation links too.
- **The profile is built in Python and counted by the scorer.** Candidates are
  picked from each page on its own, as a brief's are; every key and count comes
  from the scorer CLI. The rules and the weight are in
  [docs/methodology](../methodology/README.md#site-index), and the profile
  carries its own version.
- **The user agent is `OpenOptimizeBot/<version> (+<guide>)`.** Its first word
  is the bot's name, so a `robots.txt` group for `OpenOptimizeBot` applies to it
  (the old `Mozilla/5.0 (compatible; OpenOptimize/0.1; ...)` matched only `*`
  groups). `OPENOPTIMIZE_INSTALL_NAME` adds a self-hosted install's name.
  Every page read uses it, brief builds included.
- **Rate.** No faster than the site's rate, or the `Crawl-delay` in
  `robots.txt` for our bot if that is slower.
- **Locks**: workspace, job, site, the workspace's advisory lock for pages (only
  when addresses move), pages in id order, their addresses, the site's own
  `SitePage` rows, then page links.

## Consequences

- A page two overlapping sites share has one profile, weighed against whichever
  site read it last. Sites rarely overlap, and link suggestions read the profile
  of the site the brief is written for.
- A page turned away by bot protection costs money every day it is read again.
  The site screen says how many pages were turned away and links to the guide
  page on letting OpenOptimize in.
- Published IP ranges for the hosted service come with the hosted service.
