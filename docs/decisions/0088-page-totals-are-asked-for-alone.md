# 0088: A page's total is asked for by page alone

**Status:** accepted (2026-12-27). Corrects
[0071](0071-search-console-figures.md) and
[0081](0081-everything-search-console-has.md).

## Context

0071 asked for pages by country, and every total was those rows added up. We took
it that rare searches were only left out when a search was named. The first import of a
real property showed otherwise: most of its impressions, and all of its
clicks, were missing.

What Google gives, checked for final days of two real properties in web search:

| Asked for by | What comes back |
| --- | --- |
| day, country, device, or country and device | Everything |
| page | Everything. Adding up gives the same or more, as two pages in one result count twice |
| page and country, page and device, page and search | Only part: rare searches are left out, and whole pages with them |

Google's documentation only says that it may drop rows when grouping by page or
search, and that rare searches are left out whenever a filter is used. It doesn't
mention countries or devices beside a page.

## Decision

- **A total is only ever made of rows asked for by page alone**, or is the property's own.
  `PageDay` is asked for that way and names no country. Every other source has the same in a table
  of its own, `SourcePageDay` (`Kind.PAGE_TOTAL`).
- **Splits are kept, as splits.** `PageDeviceDay` has pages by country and device, for web search
  too. It is never added up into a total. `site_figures` says when what it gives is `partial`, so a
  screen can too.
- **Totals by country and device for a site** are whole only when they are the property's own, which
  name no page. Added up from pages they are partial.
- **Days imported the old way are read again** by the next import that covers them, and
  replaced one day at a time. `SearchDay.by_page` marks the new ones. A day Google no longer
  has keeps the part we have, and the window counts it as one without rare searches. New days are
  read first, then these, oldest first, as Google drops those next.
- **An answer with clearly less than we hold never replaces it.** Google can answer with nothing for a
  moment. The day stays as it was and the next import asks again. For a day imported the old
  way, automatic imports stop after three tries, and an import someone starts always asks. Pages and searches are judged apart, so a
  day with fewer searches than before still gets its pages' whole figures.
- **A whole day beats part of one.** The narrowest property still wins a page's day (0071), unless its
  copy of that day was imported the old way and a broader one has all of it. Otherwise a property that can't be read any
  more would keep the site's figures too low for good.
- **Each day's pages are checked against Google's own total for that day.** If clicks or
  impressions are more than a tenth lower, and by at least 10, the day is marked `short`, logged, and
  counted in the window. In web search it is asked for by up to three imports. A day Google cut
  short is left out of this check: that is already said. The log names the property by its ID, never its address or its figures.
- **Search appearance stays as it is**, by page with a filter, as Google gives it no other way.
  It can be partial.

## Consequences

- Site totals and page figures go up once the days are read again. For 16 months of a property
  that is about a thousand requests.
- An import makes one more request for each day of each source besides web search.
- Release 1.6.0 has no column for this, and tells the new days by their empty country.
  Upgrading from it marks those days, so they aren't read a third time.
- Not checked with real figures: pages by country in Discover, Google News and generative AI. Their
  totals are asked for by page alone, so they don't depend on it.
