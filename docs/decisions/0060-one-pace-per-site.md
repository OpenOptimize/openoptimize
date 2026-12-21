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

- **One request to a site at a time.** Before each request a thread takes the
  site's pace lock, a Postgres advisory lock, and keeps it until the request is
  answered. Postgres hands such a lock out in the order it was asked for, so
  threads queue in turn. A thread that has waited a minute steps out to show its
  job is alive and joins the back of the queue (see below), so order is kept
  for waits under a minute; past that nothing is starved, but order is not
  promised. The lock has a lock space of its own (a
  two-key advisory lock), so it can never be confused with another lock, such as
  a workspace's lock for pages.
- **A full gap between requests.** The thread holding the lock waits until a
  full gap has passed since the site's last request (`Site.sent_at`), then,
  holding the site's row for one short transaction, reads the clock and notes
  that time as its request's. The request goes right after. The time is read
  once the row is held, so a thread held up behind a site edit or a page's write
  notes the time it really goes. The only slack is the moment between noting the
  time and the request reaching the site: building its client and opening the
  connection.
- **One clock.** Times are seconds on the database's clock, so every thread and
  every worker shares one, whatever their machines' clocks say.
- **A paid read takes its turn, then sets its cost aside, then notes when it
  goes.** A worker stopped while waiting has set nothing aside, a run that lost
  its job or its site meanwhile never pays, and a hold-up while it sets its cost
  aside (waiting for its job's row) never brings it close to another request.
  When its answer comes, the answer's time is noted: the next request waits a
  full gap from it. The time only moves on, never back, though a time ahead of
  now (the database's clock stepped back) holds the site up no more than a gap. A page paid for in the
  last day sends nothing and notes nothing.
- **No transaction stays open while a thread waits.** It sleeps out the gap with
  no transaction and no row held, so a long `Crawl-delay` never trips an
  idle-transaction timeout and a page's write is never held up behind it.
- **The job stays alive while it waits.** A thread waits in the queue for at most
  a minute at a time, and sleeps out a gap a minute at a time, showing its job is
  alive in between (`jobs.heartbeat`), so a long queue or crawl delay never lets
  the job go stale. A thread that finds its job was lost stops waiting.
- **A site deleted while a thread waits** ends the run: no request goes, plain
  or paid.
- **Waits run outside the event loop.** A plain read used to wait inside its
  async request. Each request now runs on its own, inside its turn, and the turn
  is taken in ordinary code, after the address lookup, so it can use the
  database. Cookies a redirect sets or deletes still carry to the next request.
- **Locks.** The pace lock is taken before any row and held through the request.
  Nothing that holds a row ever waits for the pace lock, so no wait goes in a
  circle. It is a session lock, let go of in a `finally` and by Postgres when a
  worker's connection ends.
- **The pace is per site.** Two overlapping sites on one host each keep to their
  own rate, as before.

## Consequences

- Any number of site threads or workers read a site no faster than its rate, and
  never two requests to it at once. More threads help only when several sites
  are read at once.
- A paid read is sent to the page-fetch service, which reads the page on its own
  schedule; no other request to the site goes until it answers.
- A thread waiting for the site's turn keeps its database connection, for up to
  a turn per thread ahead of it. While it is queued, the connection is in the
  one statement that asks for the lock.
- A site's edit rewrites `sent_at` with the value it read under its own row
  lock, so it never moves the pace back.
