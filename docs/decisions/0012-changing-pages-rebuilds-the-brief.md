# 0012: Changing a brief's pages rebuilds the brief

**Status:** accepted (2026-12-14)

## Context

Record 0011 let a person choose a brief's pages once, before the first build.
After that the choice was fixed: to try a different set they made a new brief
and lost the draft's place. The maintainer wants the pages to be something a
professional can keep adjusting from inside the brief.

## Decision

- A built brief has a **Pages** view in the brief panel. It lists every
  result the brief recorded, grouped by keyword, with the pages it read
  ticked. A page that was read shows its word count and its own score; one
  that was not shows the reason. Presets tick the top 10, the top 20 or all
  results for each keyword.
- **Rebuild brief** sends the ticked pages to the same endpoint as choosing
  them up front (`POST /briefs/{id}/pages`), which now also accepts a ready
  brief. The same build job runs with the same rules: at least three pages,
  no upper limit, exactly the ticked pages are read.
- The rebuild is a **whole new build, not an incremental edit**. Terms,
  ranges and structure targets all depend on the full set of pages, so there
  is one code path and a rebuilt brief is identical to one built from those
  pages in the first place. The search and page fetches come from the cache,
  so it makes no new paid request.
- The **draft is kept** and re-scored on the server when the rebuild lands,
  so the score in lists matches the brief now in force.
- If the rebuild **fails**, the brief returns to ready with its previous
  data and previous page choice, and carries the reason in `error`. A first
  build that fails still fails as before.
- While a rebuild runs the brief shows the building screen, as a first build
  does. Editing waits for it.
- Only the workspace's members can change pages. A share link cannot.

## Consequences

- Any result the search returned can be ticked, including ones the skip
  rules left out, except a result whose address could not be worked out.
- Word counts and scores exist only for pages that were read. Showing them
  for every result would mean fetching every result on every build.
- A rebuild counts toward the limit on briefs being built at once.
- Results beyond the first twenty of each search are not offered; searching
  deeper from this view is left for later.
