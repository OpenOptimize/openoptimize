# 0085: Google's newest days are kept apart until they are final

**Status:** accepted (2026-12-26). Refs #406. Changes
[0071](0071-search-console-figures.md), which only ever asked for final figures. Builds on
[0081](0081-everything-search-console-has.md) and
[0082](0082-work-that-comes-round-again.md).

## Context

Google's final figures are usually two or three days old, and sometimes older. Its API also
gives the days since (`dataState: "all"`), and says they can still change. People watching a
new page want to see them.

Google's documentation says the answer names a `first_incomplete_date` when it is grouped by
date and the range has days still being counted, and that figures from then on may change
noticeably. It doesn't say how that behaves for each type of search, or for generative AI.

## Decision

- **Two tables of their own**: `ProvisionalDay`, the property's total for a day, and
  `ProvisionalPage`, its pages. Nothing marks such a day as held, so an import still asks for
  it once it is final, and no table of final figures ever has a provisional row.
- **No searches, countries or devices.** Searches cost the most quota, and all of it is
  fetched again anyway.
- **For every source**, the days after its own last final one, up to ten days back. A
  source that Google refuses, or gives no answer for within 20 seconds a try, is skipped
  that time.
- **Refreshed after every import**, so about every six hours with automatic imports on. Each
  refresh replaces everything there was for the source, in one transaction.
- **A job of its own, last in line.** It is queued once an import has finished, and gives way
  to every other long job between requests, so it can't delay final days or an import someone
  started by more than the request under way. While any import waits for Google's quota it asks
  for nothing. A failure ends it quietly: the import has already succeeded, and the next one
  brings another try.
- **Final figures delete the copy in the same transaction** that writes them, with
  anything left of the days before. The final total comes first, with the list of days, and
  the pages minutes later: until then the day has none. So a day is never there twice, or half replaced.
- **An address only a provisional day named goes with it.** Addresses are kept and exported,
  and one Google only gave for a while is not history.
- **A copy is good for two days.** After that it is not read, and housekeeping deletes it. If
  final figures never come, it is not kept as history.
- **`figures.py` leaves them out.** Everything shown and ranked by today is made of final
  figures, and so are totals and comparisons. A reader has to call `provisional_figures`, which
  gives the days with the rows, which of them Google is still counting, which may lack pages
  because Google had more than it gives, and whether they are counted by property or by page
  (0081). A day none of whose pages are the site's isn't given, even if it was cut short. It leaves out any day that one of the site's
  properties has final for the same addresses, so the two can be shown side by side.
- **Google's date only says which days are still being counted.** All of them are
  provisional, with or without that date, because Google hasn't called them final.
- **Not in a workspace's export**, as they would be out of date by the time it is opened. They
  are deleted with the property and with the workspace.

## Consequences

- The window says which dates are provisional and that Google can change them. Nothing else
  shows them yet.
- About ten requests more each time, and one or two for each source and day it has pages for:
  some 40 with three days and every source, or 160 a day for each property.
- Comparing a provisional day with a final one misleads: it is usually too low. Whatever shows
  one has to say so.
- Only a real property shows how each source answers.
