# 0071: Search Console figures are kept by property and day, and joined to sites when read

**Status:** accepted (2026-12-23). Refs #327. Builds on
[0053](0053-sites-scopes-and-markets.md), [0059](0059-site-index.md) and
[0070](0070-google-connection.md).

## Context

Internal links, and later reports, need a site's queries, clicks, impressions and
positions. Google gives them by property, and a property is not a site: a domain
property can hold several sites, a site can use several properties, and two of
those can hold the same page. A site's scopes also change after an import.

Google gives at most 25,000 rows a request and 50,000 a day for each property,
keeps 16 months, limits how much can be asked for, and leaves rare queries out.

## Decision

- **One copy for each property**, however many sites use it (`Property`,
  `SiteProperty`). Rows are stored whole, with the address as Google gave it.
  Which site a row belongs to is worked out when it is read, so changing a site's
  scopes needs no new import, and a row that matches no page is still there.
- **By day, twice.** `PageDay` is Google's own total for a page, asked for by page and
  nothing else. `QueryDay` is by page, query and country. Rare queries are missing from
  the second, so a page's totals only ever come from the first. Search type is web only.
- **A page's total is never split.** We first asked for pages by country. On a real property
  that left out every page and click that had no query Google would name, the same as asking by
  query. Google's documentation only says that it may drop rows when grouping by page. Days
  imported that way are read again by the next import that covers them. `PageDay.country` is empty
  on the new rows, which is how they are told apart. An answer with clearly less than is held never
  replaces it. Until a day is read again, a broader property's whole copy of it is used first.
- **Each day's pages are checked against the property's own total** for that day. Adding up
  pages gives the same or a little more. More than a tenth less, on a day Google didn't cut
  short, is logged.
- **Addresses and queries are written once** per property and pointed at by
  number. These are the largest tables in the app.
- **Nothing counts twice.** For each page and day, a site takes the figures of
  its most specific property that holds the page and has that day: the longest
  address first, then the longest domain. A broader property fills in days the
  narrower one lacks. `googledata/figures.py` is the only place that decides
  this, and everything that shows or ranks by these figures reads it there.
- **A day is all or nothing.** Each day is one transaction, marked by a
  `SearchDay` row. An import first asks which days have final figures, then
  fetches the ones not held, newest first. Stopping loses only the day under way,
  and starting again carries on.
- **A day whose pages repeat a row is read again**, up to three times. Google puts rows
  with equal clicks in no fixed order, so one can be on two pages and another on
  none. A day that never adds up is counted with the ones Google cut short.
- **Final figures only.** Google may still change fresh ones, and asks that
  the same data isn't read twice.
- **It never holds anything up.** The import runs on the thread kept for long
  jobs, so brief builds don't wait. After ten minutes it queues a new job for the
  rest, so reading a site's pages gets a turn. When Google's quota is full the
  job ends too, and a new one starts after 15 minutes, then 30, up to four hours,
  for as long as it takes. Five tries in a row that end with no
  answer, and with no day finished between them, are given up on.
- **An import waiting for its turn uses the connection there is when it runs.**
  Reconnecting lets it carry on. With none, it stops and says so.
- **Started by hand**, as there is no scheduler (0005).
- **Stopping changes a mark.** Each import has an id on the property. Stopping
  clears it, and a job whose id is no longer there writes nothing.
- **Choosing a property checks Google**: the account named has to be able to
  read it at that moment. One already chosen isn't checked again. The list names
  the properties the person was shown, and is refused if they have changed: a
  property left out loses its figures.
- **The person who asked is checked all the way through**, before each day is
  written and between requests. A day already being written when they lose the role
  is kept, as if it had finished just before. The same goes for a disconnect. The first day is fixed when the import is
  started; the last is not, so one that runs for days also takes the days that became
  final meanwhile.
- **A property no site uses is deleted**, by a job, a day at a time. It
  stops if a site takes the property up again, and is tried again if it fails. Disconnecting Google deletes
  nothing.
- **Locks:** the workspace, the membership, one change at a time per workspace,
  the site, its `SiteProperty` rows, then the property, before any brief
  (0040). The figures are written only by the job that holds the property, so
  they are not in the lock order.

## Consequences

- A site's totals can be lower than Search Console shows for a very large
  property. The count of days cut short is kept and shown.
- Reading a site's figures filters by address each time. The addresses are few
  beside the figures, and both are indexed.
- Discover, News, image and video figures would need a search type on each row.
- An export holds every row, with addresses and queries by number, and never the
  token. It can be large.
