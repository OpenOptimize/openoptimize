# 0029: Import a published page into a new draft

**Status:** accepted (2026-12-16)

## Context

A writer needs the main content of a public page in the editor to score it
against a brief. Brief building uses flattened evidence blocks that cannot
recreate nested lists, links or tables.

## Decision

- Import is available on a ready brief with an empty draft. To keep
  another draft, duplicate its brief. The import endpoint returns the
  extracted HTML. Tiptap reads it with the editor's existing schema, and the
  usual revision-checked save runs the scorer and stores the draft.
- Use the shared page cache and Trafilatura's rich main-content extraction,
  keeping repeated passages as part of the draft.
  Cache new fetches with their final URL so relative links and images resolve
  against the page that supplied the content. Older cache entries resolve
  against the requested URL. Pictures stay at their original addresses.
- Imports use an eight-second direct fetch budget and a twelve-second
  fallback service timeout. Direct requests connect to checked public addresses at
  each hop. Cached addresses and the destination reported by the fallback
  are also checked. The hosted service controls its own connections and
  redirects from its separate network.

## Consequences

An unreadable page or a competing save leaves the stored draft intact. The
import is a one-off copy and uses the same brief and scoring method as a
draft entered by hand.
