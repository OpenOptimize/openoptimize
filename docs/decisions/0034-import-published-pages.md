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
  The separate import cache keeps successful direct reads and raw results
  paid for through the page-fetch service for 24 hours, even if the latter
  fail import checks. Each import cache write removes expired entries and
  abandoned temporary files older than 24 hours; each builder cache write
  removes abandoned temporary files of that age. An unreadable cached
  fallback still allows a fresh direct read and prevents another paid
  request until it expires. A reply from the service that does not say what
  it cost is recorded as one estimated credit. Any reply the service may have
  charged for is kept as paid, even an empty or unreadable one. The builder
  and imports spell an address the same way in the cache (lower-case host,
  no default port, no fragment). Paying for an address holds a file lock for
  it in the cache folder, and the cache is checked again under that lock, so
  a builder and imports, or two imports, never pay for the same page twice. Cache the final URL so
  relative links and images resolve against the page that supplied the
  content. Pictures stay at their original addresses.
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
