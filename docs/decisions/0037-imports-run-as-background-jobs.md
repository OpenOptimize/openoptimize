# 0037: Imports run as background jobs

**Status:** accepted (2026-12-17)

## Context

Importing a published page (decision 0034) ran inside the web request. A
direct read can take eight seconds and the page-fetch service twelve more,
plus text extraction, close to the 30-second web worker limit. The app has
three web workers, so a few slow imports at once left the editor unable to
answer anyone else.

## Decision

- An import is an `import_page` job on the Postgres job queue (decision
  0005). `POST /api/briefs/{id}/draft/import` checks the address and the
  brief, queues the job and answers at once with `202` and the job. `GET
  /api/briefs/{id}/draft/import/{job}` gives its status, what it is doing
  and, once done, the extracted HTML. The editor asks once a second, then
  saves the page through the usual revision-checked save, as before.
- The job is read through the workspace and checks again when it runs. The
  person who asked for it (kept in the job) must still be an active member
  of that workspace's organisation (`has_access`, decision 0033), and the
  brief must still exist there, be ready and have an empty draft. Otherwise
  it fails without reading anything.
- The job row keeps what it is doing (`progress`) and what it made
  (`result`). A failure the person can act on has a plain message; anything
  unexpected shows a general "Try again" message and is logged. Trying
  again starts a new job. The page caches mean a retry never pays twice.
- Starting an import deletes finished imports older than a day, so pages
  are not kept long after the editor has collected them. A newer import of
  the same brief, from another tab, leaves an earlier one that has not been
  collected yet alone.
- The worker keeps two threads (`WORKER_IMPORT_THREADS`) that take only
  imports, beside the main thread that takes every kind. An import never
  waits behind a brief build, and two imports run at the same time. Brief
  builds still run one at a time.
- An import still marked running after two minutes is assumed lost with its
  worker and queued again once, then failed. A brief build keeps fifteen
  minutes. Each attempt holds the job like a lease: every write it makes,
  to the job, the brief or the draft's score, and every heartbeat, first
  locks the job's row and checks it is still running under this attempt's
  count. An attempt that wakes up after the job was put back, failed or
  claimed again stops without writing. This holds for every job kind.
- Each import thread puts back lost imports itself, so a retry never waits
  for the main thread to finish a brief build.
- Two workers importing the same page pay for it once: paying holds a lock
  on that address (decision 0034).
- The editor stops waiting if a job has not started after a minute, or has
  not finished after three, and says to check that the worker is running.
  These limits count real time, requests included, and a request that never
  answers is given up at whichever deadline applies. The dialog can be
  closed while the page is being read, which stops waiting for it, and
  leaving the editor stops it too. A request to start an import is given
  the start limit. An import will not start, or save, while an image is
  still uploading into the draft. Once the page is read and being saved,
  the dialog stays open, and nothing can change the draft or its SEO
  fields, typing or otherwise, until the save is settled; the screen then
  shows exactly what was saved. Only the import running now can hold or
  release the dialog. Nothing can race the save, so no writing is
  lost to it. A save already on its way first is waited for, and anything
  changed after the import's save was asked for is saved after it.

## Consequences

A slow or stuck page holds a worker thread, never a web worker. Imports now
need the worker running, as brief builds always have.
