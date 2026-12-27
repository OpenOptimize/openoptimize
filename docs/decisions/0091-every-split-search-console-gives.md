# 0091: Every split Search Console gives is kept, hours and branded searches included

**Status:** accepted (2026-12-28). Refs #429. Changes
[0081](0081-everything-search-console-has.md), which left these out. Builds on
[0088](0088-page-totals-are-asked-for-alone.md).

## Context

Figures are to be queried freely, through the API and by AI agents, for longer than Google keeps
them. A split that wasn't imported can't be worked out later: country and device were each kept
beside a search, but never both, so "this search, on mobile, in Australia" had no answer. And a
day Google has dropped can't be asked for again.

What Google's documentation says, read on 28 December 2026:

- Any number of dimensions can be grouped, apart from search appearance, which stays alone.
  A filter to one appearance can go with any of them.
- `hour` needs `dataState: hourly_all`, and goes back up to 10 days. Its keys carry their offset.
- `brandedClassification` can group or filter, from 21 February 2026. Google has it only for
  whole sites with enough searches, and gives no rows for the others. It can't go with a filter on
  the search. Nothing says whether it can be grouped with it. A request for that was accepted, for a
  property with no such rows.
- It doesn't say which types of search have hours or branded searches. Search Console's own branded
  filter covers web, image, video and news.

## Decision

- **Ten kinds more**, each with its own table and its own record of days, as 0081 has it, so days
  already imported gain them without being read again:

  | Kind | Split by |
  | --- | --- |
  | `query-split` | page, search, country, device |
  | `own-query-split` | search, country, device, for the whole property |
  | `appearance-total` | appearance, for the whole property |
  | `appearance-split` | appearance, page, country, device |
  | `appearance-query` | appearance, page, search, country, device |
  | `brand` | branded or not, country, device, for the whole property |
  | `brand-page` | the same, by page |
  | `brand-query` | each of the property's searches, branded or not |
  | `hour` | hour, for the whole property |
  | `hour-page` | page, hour |

- **The coarser kinds stay.** Google gives 50,000 rows a day at most, and the finest split
  reaches that first. What it leaves out is still in the others.
- **All of them are splits**, so none is ever shown as a total. Only daily totals and pages asked
  for alone are whole.
- **Hours are kept for final days only**, and only asked for up to 8 days back. By then they are
  settled, and none of the day has gone. They wait for the day's total, so they run two or three days
  behind like the rest. They are read before anything else that isn't web search, because a first
  import can take longer than Google keeps them. For the same reason each job of an import asks
  again for hours it got no answer for, and a refusal rests them for a day, never a month.
- **An hour is stored as a moment**, under Google's own day, which follows Pacific time.
- **Branded searches are asked for where Search Console shows them**, from the day Google has
  them. A property Google doesn't tell them apart for has the day marked as held, with no
  rows. If Google starts later, days already held aren't read again. A day whose
  hours come to far less than its total is marked as falling short. So is one with no pages by hour
  and 100 impressions or more.
- **A day is only called missing if Google could have given it.** The API gives each kind the
  number of days it would have (`of`). For hours that is the days held and those Google still has:
  an older one is gone, not missing.
- **The list of a day's appearances is read once** for the four kinds that start from it.

Left out: hours of the last two or three days, hours of generative AI, and hours by search.

## Consequences

- With made-up rows for one busy property of 5,000 pages, web search alone grows by about 18 MB a
  day, so 9 GB for 16 months, on top of about 12 GB. The row counts are assumptions: 16,000
  searches of pages a day once split, 20,000 pages by hour. Only the size of a row was measured,
  167 to 212 bytes. A quiet site needs a small part of it.
- A day of web search takes 7 requests more, or 5 once Google has let go of its hours, and 2 more
  for each appearance. The first automatic import after upgrading fills in every day held, which can
  take many hours.
- Hours can't be filled in for the time before this, or for days an import missed for over a week.
- Whether Google gives hours or branded rows for each type is only known once a real property that
  has them is imported. A kind it refuses is left alone, as 0081 says, and shown.
