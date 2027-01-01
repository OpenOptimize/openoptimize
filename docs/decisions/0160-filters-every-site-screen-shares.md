# 0160: Filters every site screen shares

**Status:** accepted (2026-12-31). Builds on [0094](0094-search-console-figures-are-queried-freely.md),
[0110](0110-a-sites-pages.md) and [0113](0113-the-search-console-screen.md). Refs #437.

## Context

Each screen had a flat list of filters that all had to hold, with two ways to match text. Search Console filtered only its table,
so the chart above it was of something else. Reports, saved filters and groups need the same thing, so it is built once.

## Decision

- **One way to write them**, read by `backend/filters/tree.py` and `frontend/src/lib/filters.ts`. A list means every one has to hold.
  `{"any": [...]}` and `{"all": [...]}` say so by name, and one can sit inside another, one level down. Links from before still
  open. They are kept in the page's address, so a link opens the same view.
- **A condition on a query, page, country or device decides which of Google's rows are counted.** It changes the totals, the
  chart and every list. They can still differ, because Google leaves more out of some lists than others. The screen says by how much where the two are counted the same way. **One on a figure picks rows of the list** and leaves the chart, as a day has
  no "queries with 10 clicks". The screen says so.
- **"Or" between the two is only for a list of the thing named**: queries with a word in them, or with 10 clicks, in the list of queries. In a
  list of pages it is refused, with the reason.
- **A filter on queries can't count searches Google hides.** Google leaves them out of its lists of queries and puts them in its totals
  unless a query filter is used ([Google's help](https://support.google.com/webmasters/answer/17010575)). The totals are then
  lower than the real ones, "isn't" and "doesn't contain" included, and the screen says so. A filter on pages alone keeps them.
- **On Pages and Opportunities, a condition on queries means Google showed the page for at least one such query** on the dates
  shown. Several joined by "and" are about the same query. There is no country or device there, as each page keeps
  all of its figures. For people who may not see figures, a condition on queries or figures matches nothing, "not" included, so
  a filter can't tell them what is hidden. One on a change does nothing until there are fair dates to compare, so it does nothing for them either.
- **Only Postgres runs a regular expression.** The engines in Python and browsers can hang on a short one. Postgres ran the usual
  examples, such as `(a+)+$`, in under a millisecond on 5,000 characters, and an answer stops after 25 seconds whatever happens.
- **Patterns follow Search Console**, which [uses RE2](https://support.google.com/webmasters/answer/17011165): found anywhere, whatever the capitals, unless one starts
  with `(?-i)`, and [up to 4,096 characters](https://developers.google.com/webmaster-tools/v1/searchanalytics/query). `\b` is rewritten, because it is a backspace in Postgres. Looking
  ahead or behind and going back to an earlier group are refused, as in RE2. `\p{…}` and named groups are too, though RE2 has them, and so are a few spellings Postgres reads differently, such as `[\w-.]`.
- **A position is compared to two decimals and a CTR to a hundredth of a percent**, so 3.004 is "at most 3" in every list and 3.04 isn't.
- **Questions, buying words, comparisons and "near me" are fixed lists of English words** in `backend/filters/words.py`. The buttons say so. A site in
  another language can use a pasted list or a pattern.
- **An address can be typed whole, without its scheme, or as a path**, which is that path on any of the site's hosts.

## Consequences

- On 1.7 million made-up rows (100,000 queries, 5,000 pages, 56 days), the chart and the list each took 0.2 to 5.4 seconds with a filter, and 3.3
  to 4.1 with none, on a busy machine. Nothing is kept ready-made for filters.
- The public API keeps its own flat filters for now.
- A pasted list too long for an address is kept on the server ([0161](0161-saved-filters-and-long-lists.md)).
- Filters on country and device beside the menus of the same name have to hold as well as them.
