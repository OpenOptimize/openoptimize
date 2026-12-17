# 0034: Import a published page into a new draft

**Status:** accepted (2026-12-16)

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
  page-fetch service for, including one it rejected and keeps for this
  reason, counts as a paid fallback: an import never pays for it again.
  The separate import cache keeps successful direct reads for 24 hours.
  Each import cache write removes expired entries and abandoned temporary
  files older than 24 hours; each builder cache write removes abandoned
  temporary files of that age.
- Every payment to the page-fetch service is kept as its own record, apart
  from the page caches: this address was paid for, at this time, and what
  it returned, if anything. It is written as soon as the service answers,
  before the reply is read, so a reply that is cut off, compressed, empty,
  unreadable or unsuccessful still counts as paid. Nothing else writes it:
  a later direct read, failure or race cannot erase it. Neither the builder
  nor an import pays for an address with a record younger than 24 hours. A
  reply that does not say what it cost is recorded as one estimated credit.
- Every cache entry and lock uses one spelling of an address: lower-case
  scheme and host, no default port, a path of at least "/", no fragment.
  Lookups also try the address as it was given, so entries written before
  this still count.
- Paying for an address holds a lock for it in the cache folder, and the
  caches are checked again under that lock, so a builder and imports, or two
  imports, pay once between them. The builder's own entry never expires, so
  it is only written under the same lock and never replaces one another
  builder kept. Locks are file locks, with a portable fallback on systems
  that have none.
- Cache the final URL so relative links and images resolve against the page
  that supplied the content. Pictures stay at their original addresses.
- Imports allow ports 80 and 443. They have an eight-second deadline for
  direct I/O and a twelve-second deadline for fallback I/O, including DNS,
  redirects, headers and the body. Direct requests connect to checked public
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
