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

- **The site's row keeps the pace.** `Site.paced_at` holds when the site's last
  request went, or when the next is booked to go, in seconds on the database's
  clock. Every thread and every worker reads the same row and the same clock,
  so their machines' clocks never matter.
- **A wait books a turn, then sleeps without holding anything.** Under the
  site's row lock it books the later of now and a gap after the last booked
  turn, commits, then sleeps until the turn comes. Threads take turns instead of
  queueing on the lock, so a slow gap (a `Crawl-delay` of 30 seconds, say)
  never holds the row.
- **A request that goes later than its turn.** A paid read sets its payment
  aside after its wait. If no other thread booked a turn meanwhile, the pace
  moves to when the request really goes, as before. If one did, the paid read
  books a turn of its own after it, so the two are never closer than a gap.
  After a paid read's answer, the next turn booked is a gap from that answer.
- **Waits run outside the event loop.** A plain read used to wait inside its
  async request. Each request now runs on its own, and the wait comes between
  them in ordinary code, after the address lookup, so it can use the database.
- **Locks.** Each wait is one short transaction that locks only the site's row
  (`FOR NO KEY UPDATE`) and is never taken inside another transaction. It can
  wait behind a page's write, which holds the same row, but holds nothing a
  write or a workspace delete waits on in turn, so it cannot deadlock.
- **The pace is per site.** Two overlapping sites on one host each keep to their
  own rate, as before.

## Consequences

- Any number of site threads or workers read a site no faster than its rate.
  More threads help only when several sites are read at once.
- Each request costs two or three small queries on the site's row. At no more
  than 10 requests a second per site this is small beside the read itself.
- A site's edit rewrites `paced_at` with the value it read under its own lock,
  so it never moves the pace back.
