# 0047: Outside services behind one interface, and a cache that can be shared

**Status:** accepted (2026-12-20)

## Context

The brief builder pays three outside services: DataForSEO for search results
and AI answers, and Firecrawl for pages a plain request cannot read. Each was
called straight from the code that used it, and the cache that stops anything
being paid for twice was a folder on one machine.

Two things coming next need more than that. Cost per brief, with a monthly
budget, needs every paid call to say what it cost. A hosted version runs
several servers, and each one keeping its own cache folder would pay for the
same search once per server.

## Decision

- **Four roles, one interface.** `engine/providers.py` names the roles:
  `search` (search results and the targets of Google's wrapped links),
  `answers` (what AI engines say), `page` (a plain request, free) and
  `page_fallback` (a page the plain request could not read). Each is filled by
  one provider: DataForSEO, DataForSEO, this server and Firecrawl. The rest of
  the engine asks `providers.get(role)` and never calls a service's client
  itself.
- **Chosen in the environment.** `OPENOPTIMIZE_SEARCH_PROVIDER`,
  `OPENOPTIMIZE_ANSWERS_PROVIDER`, `OPENOPTIMIZE_PAGE_PROVIDER` and
  `OPENOPTIMIZE_PAGE_FALLBACK_PROVIDER` pick one, and default to what was used
  before. A name nothing provides stops the server when it starts. Adding a
  service means writing one provider and registering it; nothing else in the
  engine changes. No other services are added here.
- **A provider only sends.** Reading the cache, keeping the reply, recording
  spend and deciding what a failure means (charged or not, asked again or not)
  stay with the caller, unchanged. This keeps every rule about not paying twice
  in one place per service.
- **Every call returns its cost.** A reply carries the cost in US dollars when
  the service reports one, and nothing when it does not. DataForSEO reports a
  `cost` on every reply. Firecrawl reports credits used, which are turned into
  dollars at the entry plan's rate. The plain request costs nothing. The spend
  tally is written from these, as before.
- **No provider runs without the cache.** The caller marks the moment it has
  read the cache and found nothing (`cache.missed`). A provider called outside
  that refuses with `NotCached`, so a new code path that skips the cache fails
  its first test instead of spending money.
- **The cache can live in S3-compatible storage.** `OPENOPTIMIZE_CACHE_BACKEND`
  is `disk` (the default, unchanged) or `s3`. For `s3`, the bucket, prefix,
  endpoint, region and credentials come from `OPENOPTIMIZE_CACHE_S3_*`. Any
  storage with the S3 API and conditional writes works: AWS S3, Cloudflare R2,
  MinIO, Backblaze B2 and others. Objects are named exactly as the files are on
  disk (`serp/<digest>.json` and so on, under the prefix), so a cache can be
  copied from one to the other.
- **Locks use conditional writes.** On disk, a lock is a locked file. In
  storage, a lock is an object only one server can create (`If-None-Match`), and
  it is given back by deleting exactly that object (`If-Match`). Its holder
  rewrites it every minute, so only a lock whose server has stopped or frozen
  grows old. One older than 15 minutes, by the storage's own clock, is taken
  over by replacing exactly that object, so two waiting servers cannot both
  take it. Just before a provider is called, every shared lock the caller
  holds is checked to still be its own and to have been rewritten in the
  last nine minutes. A server that froze long enough to lose its lock, or to
  come close to losing it before a paid call could end, buys nothing. A lock write whose reply was lost is recognised
  as the server's own by the random token it holds.
- **The spend tally is one small object per paid call** under `spend/`,
  because storage cannot append to a file.
- **Storage errors count as a full disk.** They are raised as
  `CacheUnavailable`, an `OSError`, so every place that already refuses to pay
  when it cannot write the cache refuses in the same way. Only storage that
  names an object as missing counts as "no entry"; a bucket that has gone
  is a failure, not an empty cache.
- **A provider only runs for the kind of entry it fills.** The caller's miss
  names the kind of entry (a search, an answer, a page) and, for pages, the
  address. A miss for one kind never lets a different kind of call through.
  A search or answer provider cannot rebuild its caller's cache key from the
  request, so for those the check is the kind only: it catches a call made
  with no cache check at all, not one made under the wrong keyword's.
- **The client library is boto3** (Apache-2.0), with moto (Apache-2.0) as an
  in-process stand-in for the tests. No test uses a real account.
- **Credentials are never logged.** They are read from the environment, kept
  out of the settings object's printed form, and errors name only the kind of
  failure. The storage client's own debug logging, which prints signed
  request headers, is held at warnings.

## Consequences

- An install with nothing set behaves exactly as before: same files, same
  folder, same spend tally.
- Several servers pointed at one bucket share every search, answer and page,
  and pay for each once.
- Expired entries are not deleted from storage by the app, because listing
  the whole folder on every write would be slow and costly there. Reads already
  ignore them. A bucket lifecycle rule that deletes objects under
  `page-import/`, `page-paid/`, `serp-cut-off/`, `ai-failed/` and `google-entities-failed/` after two days
  keeps the bucket tidy; it is optional. Another can delete `ai-check/` after 30
  days (decision 0077).
- Each wait for a held lock asks the storage at most four times a second.
- Storage requests time out after a few seconds and are tried twice, so a
  stalled bucket fails like a full disk instead of holding a build. In a page
  import, cache reads run off the request's event loop so its deadline still
  holds. Lock and payment writes, and the reads made while a lock is held,
  still run on it: each is one short request, and one abandoned part-way could
  leave a lock or payment record wrong. With a stalled bucket, an import can
  take some seconds longer than its deadline before it fails. It never pays
  twice for that.
- As on disk, the record that a page was paid for is written once the
  page-fetch service has accepted the request. If that write fails, the next
  attempt can pay again. This is unchanged by this decision.
- Cost per brief and budgets can now be built on the replies' costs; that is a
  later change.
