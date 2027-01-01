# 0159: Filters choose the rows of a report, and leave its figure alone

**Status:** accepted (2026-12-31). Builds on [0150](0150-reports-are-registered-and-share-one-screen.md) and
[0160](0160-filters-every-site-screen-shares.md).

## Context

A report's table can be long, and people want part of it: one folder, searches with a word in them, those with some clicks. 0160 has one way to write that for every
screen of a site. In Search Console such a condition changes what is counted. A report's rules need the whole site, such as its usual click rate, a page's best
month, or which pages share a search.

## Decision

- **Filters choose rows of the table once the report is worked out.** The headline, the chart and each row's figures stay as they were, and the screen says so
  while a filter is on. Counting only some rows would change what is usual for the site, and so which rows are there.
- **Each report says what it can be filtered by**: the search or the address, and those of clicks, impressions, CTR and position that are its columns.
  A report that says nothing has no Filters button, so one written before this still works.
- **They mean what they do in Search Console.** They are written and read as in 0160, a test compares the two, and Postgres
  judges what is asked of a query, as Python has other rules for some capitals and spaces.
- **They are in the page's address, and aren't saved with a report.** The site's saved filters ([0161](0161-saved-filters-and-long-lists.md)) can be
  chosen here, as on every other screen.
- **The public API's reports have none yet.** Their `search` finds words in a name or address. The Search Console query takes them as `where`.

## Consequences

A report of searches can't be filtered by page, as each search's page is looked up only for the rows shown.
