# 0081: Everything else Search Console has is kept apart, by source and by kind

**Status:** accepted (2026-12-26). Refs #383. Builds on
[0071](0071-search-console-figures.md) and
[0072](0072-search-console-and-pages.md).

## Context

0071 imports web search by page, by query and by country. Google drops a day after
16 months, so anything not imported by then is lost. The rest is wanted for later
reports: devices, the property's own totals, search appearance, the other kinds of
search, and generative AI.

What Google's documentation says, read on 26 December 2026:

- A request returns up to 25,000 rows, and a day up to 50,000 **for each search
  type**. 0071 said for each property.
- Totals by property and totals by page differ. Search Console's chart counts by
  property: two pages of a site in one result are one impression. Grouping or
  filtering by page always counts by page. `discover` and `googleNews` can't be asked
  for by property.
- Search appearance can't be grouped with anything else. You list the appearances
  first, then filter to each one.
- `discover`, `googleNews` and generative AI have no position.
- Generative AI is a `scope` on `web`, `webMultimodal` and `discover`, with data
  from 18 May 2026.
- It doesn't say which groupings are refused for each type. Search Console's own
  reports leave out queries and devices for Discover, and queries for Google News and
  generative AI.

## Decision

- **The figures the app reads are not touched.** `PageDay` and `QueryDay` stay as
  they are, web search by country. Everything new has its own table with a `source`:
  `PropertyTotal`, `PropertyDay`, `PageDeviceDay`, `SourceQueryDay`,
  `QueryDeviceDay` and `AppearanceDay`. A reader of the first two can't pick up a
  device split, images or generative AI by mistake.
- **Pages by device are a second request, not a column on `PageDay`.** Splitting by
  device makes up to three times the rows, so a big property would reach Google's
  limit sooner and today's totals would lose detail. Queries by device are a
  request of their own for the same reason. The price is that the same clicks are
  stored twice, split in different ways.
- **Generative AI is a source of its own** (`web-ai`, `multimodal-ai`,
  `discover-ai`). Google counts it inside the overall figures, so the two are never
  added up.
- **`figures.py` still decides what counts.** `source_days` gives a site's
  figures for one source and one table, and takes an address's day from the most
  specific property that holds it **for that source and kind**. `property_totals`
  gives one property's own figures. Those name no page, so they can't be cut down to a
  site or added to another property's. Appearances are never added together, as
  one result can have several.
- **The property's plain total for each day is kept too.** The request that asks
  which days a source has returns it, so it costs nothing, and it's stored at once,
  whatever Google says about the split. The split by
  country and device could fall short of it, and the documentation doesn't say they
  always agree.
- **A missing position is empty, never 0.**
- **Each kind keeps its own record of the days it has** (`SearchPart`: property,
  source, kind, day, and whether Google cut it short). An import fetches only what
  isn't there. So days imported before this gain the rest without being
  read again, and a kind added later to `kinds.py` is filled in alone. A day Google no
  longer has isn't in its list, so nothing touches what is held for it.
- **A quiet source costs one request an import.** Google leaves out days with no
  figures, so they are never asked for.
- **Web search comes first, whole, newest day first**, and pages are joined to it
  then. The rest follows **oldest day first**, as those are the days Google drops
  next. Each kind of a day is one transaction, so stopping loses only
  the one under way.
- **One kind never holds up the others.** When Google refuses a kind for a day, or gives
  no usable answer, the import goes on to the next kind. Without an answer it first
  checks that Google still answers for web search. If not, everything pauses, as 0071
  says. Days without an answer are tried again once the rest is in, after a pause,
  five times at most, so newer days are never kept waiting. The same goes for a day of
  web search, but an import that ends without one says it failed.
  The progress shown counts days gone through, so a refused one counts, and what is missing
  is listed for each kind.
  A day Google lets go of while it is read is not kept, as part of a day must never
  pass for all of it.
- **A kind that fails three times in a row is left alone** (`SearchGap`): for a day if
  Google has given it before or only failed to answer, and for 30 days if it never has.
  A source whose days it refuses to list is left at once. An import started by hand
  asks for all of them again. A refusal for lack of access is only put down to the kind
  once web search can still be read. A full quota pauses everything and is never put down
  to a kind.
- **A day missing from one kind shows.** The daily totals say which days a source has,
  so the window can say "478 of 480 days" for a kind that is short.
- **What is asked for** is what Search Console's own reports show, plus the queries
  of generative AI, where the documentation is silent. Finding out costs three
  requests. Discover and Google News are never asked for queries, nor Discover for
  devices.

Left out: hourly and unfinished figures, branded queries, and one table of every
split at once.

## Consequences

- These are by far the largest tables. With made-up data for 5,000 pages, two
  properties that overlap completely and 90 days, rows went from 4.2 million to
  14.9 million, and the size from 0.7 GB to 2.6 GB. Sixteen months of that is about
  14 GB. A quiet site needs a small part of it.
- Reading a site is as fast as before, with the same answers. Medians before and
  after: site summary 43 and 45 ms, addresses with clicks 55 and 57 ms, addresses that
  match no page 137 and 171 ms, figures for 200 pages 1.7 seconds both times.
- A first import takes longer. A day with every source took about 51 requests
  against 2, and about 4 seconds to store against 1. For 16 months that is some 24,000
  requests for each property. Google's limits decide the rest, so allow several hours.
  Web search is ready long before that.
- Two transactions a day become up to 38 more, each short.
- Nothing shows these figures yet. The window says what is held, and what Google
  cut short or refused, for each kind.
- What Google really refuses is only known once a real property is imported.
