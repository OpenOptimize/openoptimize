# 0209: Internal links in the public API and MCP server

**Status:** accepted (2026-12-31, issue #73). Adds to [0094](0094-search-console-figures-are-queried-freely.md).

## Decision

- **Three read-only requests:** the report, one page's links, and the pages that should link to it. They
  call the same code as the screens. A page is named by its address.
- **For owners and admins,** as the site data already there.
- **Two MCP tools:** the report, and one page with both its links and who should link to it.

## Consequences

- No writing: an agent adds links to drafts with the tools there already are.
- Not there: the draft's own list of pages that should link to it, and saved report settings.
