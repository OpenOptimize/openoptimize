# 0059: Reading and profiling a site's pages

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
  written in a short one. The run's start time is kept on the site, and each
  page the site's run deals with is marked on the site's own row for it, so a
  run that was stopped and is picked up again skips exactly what it already
  counted, whatever other sites read meanwhile.
- **Never paid for twice.** A paid read goes through the builder's payment
  record (24 hours, and in-flight payments wait on the address's lock). For a
  site read, the payment is recorded before the request goes, so a worker killed
  while waiting for the answer never pays again: the page waits out the day
  instead. Site reads never use the builder's permanent page cache, so a page
  paid for is read afresh once the day is up, and a failure is never kept.
- **Plain first, and only what changed.** Every read is a plain request to a
  checked public address, as imports are (0034), sending the last `ETag` and
  `Last-Modified`. A `304` keeps everything as it was.
- **Paid only when turned away or failed.** The paid fallback reads a page only
  when the plain read was refused (`401`, `403`, `429`), failed (`5xx`, no
  answer, too large) or could not be decoded. Never for any other answer, such
  as a `400`, `404` or `410`, or for something that is not HTML. Charges go through the usage recorder as any job's
  do (0050), and the run's own total is kept on the site.
- **The budget is asked once, at the start**, with the most the run could cost:
  every listed page paid for at the budget's price for a paid page (half a US
  cent), the same figure the site shows. A go-ahead names the figure it was
  given for; one that names none, or a run that could now cost more, is asked
  about again. The run
  never pays past that figure: before each paid request the most it can cost
  is counted against the run, and once the answer comes, what it did cost
  takes its place, in the same transaction as the workspace's record of it; a
  record that can't be written fails the run rather than count it alone. A
  request that may have been charged with no answer keeps the most counted. A
  page already paid for in the last day is read from that payment and counts
  nothing. A page that would go past the figure is left unread, so a
  site that grew meanwhile can't spend more than was agreed. Finding pages and
  reading them never run at once for a site. Spending is written as soon as it
  is known, so the budget sees it as it happens and a stopped run loses none.
- **Redirects and canonicals never make a second page.** Where a page leads is
  its canonical if it names one, otherwise where its redirects ended. If that is
  an address inside the site that no page has, it becomes the page's own and
  the old one an alias (`redirect` or `variant`). If another page already has
  it, this page's addresses become that page's aliases, this page is kept,
  marked, and the site lists the other page in its place and reads it in the
  same run; the run's total grows by it. A page another site's run made an
  alias is replaced, on this site's list, by the page it leads to. A page that
  moved from `http` to `https` takes the `https` address. A canonical nobody has read yet is read
  at its own address before anything is kept for it, up to four reads a page
  (a fifth if another site's run made it an alias during the fourth, to list
  the page it leads to); one still unread after that only marks the page. A page whose address
  another site's run moved while it was being read is read again at its new
  address. An address outside the site only marks the page. A redirect is
  followed only to an address the site's rules allow (its scopes, skipped paths
  and `robots.txt`), and a paid read is kept only when it ended at one;
  otherwise the page is marked redirected and nothing more is asked for. Only
  the first request carries `ETag` and `Last-Modified`.
- **Marked pages are kept, and lose any profile they had**: `noindex` (meta tag or
  `X-Robots-Tag`, for every bot or ours), not `200`, canonical elsewhere,
  redirected elsewhere, kept out by `robots.txt`, refused, or failed.
- **Every link on the page is kept**, navigation included, with its anchor text,
  whether it stays inside the site, and `nofollow`, up to 2,000 a page. The
  audits need the navigation links too.
- **The profile is built in Python and counted by the scorer.** Candidates are
  picked from each page on its own, as a brief's are; every key and count comes
  from the scorer CLI. The rules and the weight are in
  [docs/methodology](../methodology/README.md#site-index), and the profile
  carries its own version. A page's counts use its own ways of writing a term
  only, so they never depend on the other pages counted with it. Pages the
  owner now skips are left out, and lose their profile unless another site lists
  them. A profile is written only while the page and the title ending are still
  what it was built from; a title ending that keeps changing while profiles are
  written fails the run, to be read again. The run is marked done only while
  the ending is still the one the profiles used.
- **The user agent is `OpenOptimizeBot/<version> (+<guide>)`.** Its first word
  is the bot's name, so a `robots.txt` group for `OpenOptimizeBot` applies to it
  (the old `Mozilla/5.0 (compatible; OpenOptimize/0.1; ...)` matched only `*`
  groups). `OPENOPTIMIZE_INSTALL_NAME` adds a self-hosted install's name.
  Every page read uses it, brief builds included.
- **Rate.** No faster than the site's rate, or the `Crawl-delay` in
  `robots.txt` for our bot if that is slower. Every request keeps to it,
  redirects and paid reads included, timed from after the address lookup.
  `robots.txt` is read over `https`, and over `http` when `https` can't serve
  it; only a file `http` serves stands in, so no file there still allows
  nothing. Every thread and worker reading the site shares one pace, kept on
  the site's row ([0063](0063-one-pace-per-site.md)).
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
