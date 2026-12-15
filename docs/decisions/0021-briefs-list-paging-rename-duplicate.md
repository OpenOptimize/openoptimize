# 0021: Briefs list paging, rename and duplicate

**Status:** accepted (2026-12-15)

## Context

The briefs list returned every brief and filtered in the browser. That stops
working at hundreds of briefs, and a brief could not be told apart from
another with the same keyword.

## Decision

- **`GET /briefs` is paged and does the work in the database**, inside the
  workspace: `q` (keyword or name, case-insensitive), `state`
  (`building`, `choosing`, `ready`, `failed`; queued counts as building),
  `sort` (`updated`, `created`, `keyword`, `score`), `direction`, `page` and
  `page_size` (up to 200). The reply holds the page, the total, per-state
  counts for the current search, and workspace-wide totals for the stat cards.
- **"Last edited" is the later of the brief and its draft**, as the row
  already showed. Unscored briefs sort last in either direction.
- **A name is a display title, separate from the keyword.** `PATCH /briefs/{id}`
  takes `title`; blank clears it. The keyword, brief data and draft are never
  touched, and search matches both.
- **Duplicate copies a ready brief and nothing else.** `POST
  /briefs/{id}/duplicate` copies the built data, settings, pages and term
  choices into a ready brief with an empty draft, named "<name> (copy)". It
  enqueues no job, so it makes no search or page fetch and costs nothing. A
  brief that is not ready cannot be duplicated. Share links are not copied.

## Consequences

Any screen that wants "all briefs" must page or ask for a larger page. The
scoring screen asks for ready briefs, up to 200. The editor still shows the
keyword, not the name.
