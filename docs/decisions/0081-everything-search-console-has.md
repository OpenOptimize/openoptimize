# 0081: Everything else Search Console has is kept apart, by source and by kind

**Status:** accepted (2026-12-26), corrected by
[0088](0088-page-totals-are-asked-for-alone.md): pages by country and device lack rare
searches, so pages are also asked for alone. Refs #383. Builds on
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
  they are, web search by page and by search. Everything new has its own table with a `source`:
  `PropertyTotal`, `PropertyDay`, `OwnQueryDay`, `OwnQueryDeviceDay`, `SourcePageDay`,
  `PageDeviceDay`, `SourceQueryDay`, `QueryDeviceDay` and `AppearanceDay`. A reader of the first two can't pick up a
  device split, images or generative AI by mistake.
- **Pages by device are a second request, not a column on `PageDay`.** Splitting by
  device makes up to three times the rows, so a big property would reach Google's
  limit sooner and today's totals would lose detail. Queries by device are a
  request of their own for the same reason. The price is that many of the same clicks are
  stored twice, split in different ways. The split also lacks rare searches (0088).
- **Searches are also kept for the whole property, with no page named**, by country and by
  device. This is Search Console's own list of queries. It can't be worked out
  from the searches of each page: one that shows two of the property's pages counts once
  here and twice there, its position differs, and naming the page reaches
  Google's limit on rows sooner.
- **Generative AI is a source of its own** (`web-ai`, `multimodal-ai`,
  `discover-ai`). Google counts it inside the overall figures, so the two are never
  added up.
- **`figures.py` still decides what counts.** `source_days` gives a site's
  figures for one source and one table, and takes an address's day from the most
  specific property that holds it **for that source and kind**. Appearances are never
  added together, as one result can have several.
- **A property's own totals and searches name no page**, so they can't be cut down to
  a site, or added to those of a property that overlaps it. They are kept for every property,
  and `site_figures` decides when they stand for a site. It gives the rows and says how they were
  `counted`, so a screen can label them:
  - `property`, when one of the site's properties covers exactly what the site covers and
    has every day asked for. Only that one property's figures are used.
  - `page` otherwise: the page figures, or page and search figures, counted once
    across properties as before. All the days asked for are counted in one way, never some of each.
- **What "exactly" means.** An address property such as `https://example.com/au/`
  matches a site of that folder. It doesn't match if the site leaves part of it out,
  has another folder or host, or showed `http` pages on those days in that source,
  which that property doesn't hold. Any stored row that names such a page counts as a
  sign of it, search appearance included. **A domain property never matches**: it has
  every subdomain, while a site has the hosts it names. We tried working out from the
  pages seen that a domain had no other subdomain. It relied on Google giving every
  page, so it could be wrong without anyone knowing. A site with only a domain
  property is counted by page, and says so.
- **Search appearance has no such choice**: Google only gives it by page. Discover, Google
  News and generative AI have totals but no count by property, so theirs can agree with
  the pages.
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
- **A quiet source costs one request each time an import takes its turn**, every ten
  minutes at most. Google leaves out days with no
  figures, so they are never asked for.
- **Web search comes first, whole, newest day first**, and pages are joined to it
  then. The rest follows **oldest day first**, as those are the days Google drops
  next. Each kind of a day is one transaction, so stopping loses only
  the one under way.
- **One kind never holds up the others**, web pages and searches by country aside: they are
  what the app is made of, so an import that is refused those fails and says so, as before.
  When Google refuses a kind for a day, or gives
  no usable answer, the import goes on to the next kind. Without an answer it first
  checks that Google still answers for web search. If not, everything pauses, as 0071
  says. Days without an answer are tried again once the rest is in, after a pause,
  five times at most, so newer days are never kept waiting. After a day it couldn't have, a
  kind's newest missing day is asked for next, so old days Google never gives can't have the
  kind left alone before its newer ones come in. The same goes for a day of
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
  requests for each kind. Discover and Google News are never asked for queries, nor Discover for
  devices.

Left out: hourly and unfinished figures, branded queries, and one table of every
split at once. [0085](0085-provisional-search-console-days.md) and [0091](0091-every-split-search-console-gives.md)
brought these in later.

## Consequences

- These are by far the largest tables. With made-up data for 5,000 pages, two
  properties that overlap completely and 90 days, rows went from 4.2 million to
  26.8 million, and the size from 0.7 GB to 4.5 GB. Sixteen months of that is about
  24 GB, or 12 GB a property. A third of it is the searches of the whole property.
  A quiet site needs a small part of it.
- Reading a site is as fast as before, with the same answers. Medians before and
  after: site summary 49 and 46 ms, addresses with clicks 56 and 54 ms, addresses that
  match no page 141 and 138 ms, figures for 200 pages 2.1 and 1.8 seconds.
- `site_figures` took 8 to 128 ms for 28 days and 9 to 253 ms for 90, slowest for searches.
- A first import takes longer. A day with every source took about 65 requests
  against 2, and about 8 seconds to store against 1. For 16 months that is some 32,000
  requests for each property. Google's limits decide the rest, so allow many hours.
  Web search is ready long before that.
- Two transactions a day become up to 52 more, each short.
- Nothing shows these figures yet. The window says what is held, and what Google
  cut short or refused, for each kind.
- What Google really refuses is only known once a real property is imported.
