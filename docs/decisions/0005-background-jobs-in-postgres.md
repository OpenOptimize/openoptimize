# 0005: Background jobs are a table in Postgres and a small worker of our own

**Status:** accepted (2026-12-12). Scheduled work came with
[0082](0082-work-that-comes-round-again.md), which looked at Django's tasks framework again
and kept this.

## Context

Building a brief takes a minute or two (a search, ten page fetches, language
processing), so it runs outside the web request. Postgres is the only
datastore; there is no Redis. The first release has one kind of job.

Options considered:

- A library with a Postgres queue (Procrastinate, or Django's tasks framework
  with a database backend package).
- A table and a worker loop of our own.

## Decision

A `Job` table and a `runworker` management command, about a hundred lines in
`backend/briefs/jobs.py`. The worker claims the oldest queued row with
`SELECT ... FOR UPDATE SKIP LOCKED`, so several workers can run side by side
without taking the same job. A job left running for fifteen minutes is assumed
lost with its worker: it is queued again once, then failed. The brief row
carries the status and progress text the screens show.

## Why not a library

One job kind does not need scheduling, priorities, retries with backoff or a
dashboard. A hundred lines we fully understand, with tests, is less to learn
and less to keep up to date than a dependency, and nothing here is hard to
replace: `jobs.enqueue()` is the only call the rest of the code makes. When a
later phase needs scheduled work (rank tracking, refresh queues), revisit this
and prefer Django's tasks framework if its database backend has settled.

## Consequences

- The worker polls once a second when idle. That is one cheap indexed query.
- Jobs are at-least-once. A handler must be safe to run twice; building a
  brief is, because every paid request is cached on disk.
