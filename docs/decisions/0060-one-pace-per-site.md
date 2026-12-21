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

- **Threads take turns at the site's pace lock.** Before each request a thread
  takes a Postgres advisory lock for the site's pace, inside a short
  transaction. Postgres hands such a lock out in the order it was asked for, so
  threads queue and none is passed over. The thread holding it waits until a
  full gap has passed since the site's last request, notes the time on the
  site's row (`Site.sent_at`) as its own request's, and lets go. The request
  leaves right after.
- **One clock.** Times are seconds on the database's clock, so every thread and
  every worker shares one, whatever their machines' clocks say.
- **Late is safe.** A thread held up while it holds the lock notes the time it
  really goes, so the next thread still waits a full gap from it. The only
  slack is the moment between letting go and the request leaving.
- **A paid read waits its turn first**, then sets its cost aside while the run
  still holds its job, then goes. A worker stopped while waiting has set
  nothing aside, and a run that lost its job or its site meanwhile never pays.
  It holds its address's payment lock throughout, as before. After its answer,
  the next request waits a gap from that answer: the answer moves `sent_at` on,
  never back.
- **Waits run outside the event loop.** A plain read used to wait inside its
  async request. Each request now runs on its own, and the wait comes between
  them in ordinary code, after the address lookup, so it can use the database.
  Cookies a redirect sets or deletes still carry to the next request.
- **Locks.** The pace lock is the only lock a thread holds while it waits. It
  writes the site's row only once the wait is over, in one statement, and only
  if no answer moved the time on meanwhile. A page's write never takes the pace
  lock, so neither ever waits on the other in a circle. The lock is a
  transaction lock: a worker that dies lets go of it.
- **The pace is per site.** Two overlapping sites on one host each keep to their
  own rate, as before.

## Consequences

- Any number of site threads or workers read a site no faster than its rate.
  More threads help only when several sites are read at once.
- A paid read is sent to the page-fetch service, which reads the page a moment
  later on its own schedule, so for paid reads the gap is between asking it.
- A thread waiting for the site's turn keeps a database connection in an open
  transaction for up to a gap (the `Crawl-delay`, if `robots.txt` sets one).
- A site's edit rewrites `sent_at` with the value it read under its own row
  lock, so it never moves the pace back.
