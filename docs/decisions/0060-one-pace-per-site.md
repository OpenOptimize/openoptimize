# 0060: One pace per site, kept in the database

**Status:** accepted (2026-12-21). Changes the rate rule of [0059](0059-site-index.md); keeps to the lock order of [0038](0038-workspace-score-split.md) and [0040](0040-export-and-delete-a-workspace.md).

## Context

Reading a site's pages waits between requests so the site gets no more than its
rate (0059). That wait was kept by the worker thread doing the reading. With
more than one site thread (`WORKER_SITE_THREADS`), or a second worker, two
threads can read the same site at once, such as a run that was taken over while
its first attempt was still reading. Each kept its own pace, so the site was read
faster than its rate and paid reads came in faster than expected. Turning up
threads should be safe in a professional tool, so the pace has to be shared.

## Decision

- **The site's row keeps the pace.** `Site.paced_at` holds the last turn booked
  (or request sent, if later) and `Site.sent_at` the last request sent, in
  seconds on the database's clock. Every thread and every worker reads the same
  row and the same clock, so their machines' clocks never matter.
- **A wait books a turn, sleeps, then confirms.** Under the site's row lock it
  books the later of now and a gap after the last turn or request, commits,
  then sleeps until the turn comes, holding no lock on the site. Threads take
  turns instead of queueing on the lock, so a slow gap (a `Crawl-delay` of 30
  seconds, say) never holds the row. Before the request goes, it confirms
  under the lock that a full gap has passed since the last request any thread
  sent. If not, it books the turn after any already booked, so threads that
  keep booking never pass it over, and waits for that. So a thread held up
  between its turn and its request, by the machine or by setting a paid read's
  cost aside, never sends close to another's.
- **A paid read** books its turn and sleeps before setting its cost aside, as
  before, and confirms only once the cost is set aside, right before the
  request. If it has to wait for another thread's request first, it checks
  the run still holds its job, and the site is still there, before it goes.
  It holds its address's payment lock throughout, as before. After its
  answer, the next request waits a gap from that answer.
- **Waits run outside the event loop.** A plain read used to wait inside its
  async request. Each request now runs on its own, and the wait comes between
  them in ordinary code, after the address lookup, so it can use the database.
  Cookies a redirect sets still go with the next request.
- **Locks.** Each step is one short transaction that locks only the site's row
  (`FOR NO KEY UPDATE`) and is never taken inside another transaction. It can
  wait behind a page's write, which holds the same row, but holds nothing a
  write or a workspace delete waits on in turn, so it cannot deadlock.
- **The pace is per site.** Two overlapping sites on one host each keep to their
  own rate, as before.

## Consequences

- Any number of site threads or workers read a site no faster than its rate.
  More threads help only when several sites are read at once.
- What is guaranteed is the time between confirmed requests. The request itself
  leaves a moment after its confirmation, so a thread stalled in that moment can
  still land a little closer to the next. A paid read is sent to the page-fetch
  service, which reads the page a moment later on its own schedule, so for paid
  reads the gap is the gap between asking it.
- Each request costs a few small queries on the site's row. At no more
  than 10 requests a second per site this is small beside the read itself.
- A site's edit rewrites `paced_at` and `sent_at` with the values it read under
  its own lock, so it never moves the pace back.
