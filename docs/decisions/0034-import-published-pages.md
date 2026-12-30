# 0034: Import a published page into a new draft

**Status:** accepted (2026-12-16), changed by [0119](0119-the-publishing-side.md): the page's SEO title, meta
description and slug come too.

## Context

A writer needs the main content of a public page in the editor to score it
against a brief. Brief building uses flattened evidence blocks that cannot
recreate nested lists, links or tables.

## Decision

- Import is available on a ready brief with an empty draft. To keep
  another draft, duplicate its brief. The import runs as a background job
  (decision 0037) that gives back the extracted HTML. Tiptap reads it with
  the editor's existing schema, and the usual revision-checked save runs the
  scorer and stores the draft.
- Use the on-disk cache and Trafilatura's rich main-content extraction,
  keeping repeated passages as part of the draft. Imports reuse readable
  HTML already in the brief builder's cache. A page the builder paid the
  page-fetch service for and rejected is kept with its entry, so an import
  can use it without paying again. Once that payment is more than 24 hours
  old, an import reads the page directly first and falls back to the kept
  page only if that read fails: a site down for maintenance recovers, and
  where its notice pointed may no longer exist. A kept page is only
  returned once the page's own address has passed the public-address check
  in the same import; if that check fails or runs out of time, the import
  fails. A cached page whose destination is no longer public is skipped and
  the page is read again, its payment still on record. The separate import cache keeps
  successful direct reads for 24 hours. Each import cache write removes
  expired entries and abandoned temporary files older than 24 hours; each
  builder cache write removes abandoned temporary files of that age.
- Every payment to the page-fetch service is kept as its own record, apart
  from the page caches: this address was paid for, at this time, and what
  it returned, if anything. When the service answers, the record is written
  as in flight; once the reply has been read, or has failed, it is final.
  A reply that is cut off, compressed, empty, unreadable or unsuccessful
  still counts as paid. Nothing else writes the record, so no later direct
  read, failure or race can erase it. Neither the builder nor an import
  pays for an address with a record younger than 24 hours. A reply that
  does not say what it cost is recorded as one estimated credit.
- Paying for an address holds a lock for it in the cache folder from before
  the caches are checked again until the builder has kept its result. A
  second builder or import waits on the lock rather than reading a payment
  still in flight; one it finds in flight with the lock free was left by a
  payer that died, and still counts as paid. The builder's own entry never
  expires, so it is only written under the lock, and never replaces one
  another builder kept. It keeps a rejected page only if this build paid
  for it and it is not empty. A page paid for elsewhere that the build
  cannot use leaves no builder entry at all: it is unusable for that build
  only, and once its record expires a later build pays for the page itself. Locks are file locks,
  with a portable fallback on systems that have none.
- Every cache entry and lock uses one spelling of an address: lower-case
  scheme and host, no default port, a path of at least "/", no fragment.
  `manage.py normalise_page_cache` moves entries written before this to
  that spelling. Where two spellings meet it keeps the newest payment
  record; among page entries, a paid page, then a readable one, then a
  failure, the newest of each. It also turns
  the paid pages earlier versions kept in the import cache into payment
  records. It runs once per cache folder: after `migrate` in the web
  container and in `npm run setup`, and when the worker starts. Lookups use
  only the one spelling. An address an import has already checked is not
  looked up again. HTML read from the cache has any lone surrogate
  replaced, since it cannot be written out as UTF-8.
- Cache the final URL so relative links and images resolve against the page
  that supplied the content. Pictures stay at their original addresses.
- Imports allow ports 80 and 443. They have one eight-second deadline for
  all direct I/O, checks of cached pages included, and a twelve-second
  deadline for fallback I/O, including DNS, redirects, headers and the body. Direct requests connect to checked public
  addresses at each hop. Cached addresses and the destination reported by the
  fallback are also checked. The hosted service controls its own connections
  and redirects from its separate network. Its scrape gets two seconds less
  than the remaining fallback budget to leave time for the response.
- Import-specific address checks, redirect handling, connection limits and
  disabling environment proxy and certificate settings apply only to imports.
  Brief building keeps its existing fetch policy and honours the install's
  proxy and certificate settings.
- Request uncompressed responses and enforce size limits on the raw body.

## Consequences

An unreadable page or a competing save leaves the stored draft intact. The
import is a one-off copy and uses the same brief and scoring method as a
draft entered by hand.
