# 0118: Any dates can be chosen, from a calendar that shows what is held

**Status:** accepted (2026-12-30). Refs #437. Changes the dates in [0110](0110-a-sites-pages.md).

## Context

The site screens offered up to four ranges and two comparisons, in two menus. That hid why a comparison was
missing, and couldn't answer everyday questions such as how one campaign's two weeks did against another.
Search and analytics tools commonly put named ranges beside a calendar, with the comparison in the same place.

## Decision

- **One button opens both**: named ranges, a calendar, two date fields and the comparison. Nothing changes until
  **Apply**, as each change asks for every figure on the screen again.
- **The calendar shows what is held.** Days outside the first and last with figures can't be picked. Days
  between them with none, for the search type shown, are crossed out and can be, as a range may have to run
  across one.
- **A named range is offered only with every day held**, apart from the last 28 days, which always is.
  Ranges end on the last final day, not today, so **This month** is the month of that day.
- **Previous period and Last year still need every day held.** A comparison with half its days would look like
  a gain. Dates someone picks are their own choice, so they are only kept to the days held.
- **Compared dates can be of another length.** The chart sets them side by side from the first day, and stops drawing
  the shorter where it ends, or at the last whole week of it when drawn by the week. Totals are for all of each,
  a longer comparison's too, though its later days have nothing to be drawn beside. Nothing is scaled, as that
  would be a figure nobody has.
- **Uneven dates don't say what gained or lost clicks.** Seven days against 28 would make every page a loser. Clicks and
  impressions say what they were, with no arrow, and **Growing**, **Declining**, **Gaining clicks** and
  **Losing clicks** are left out. CTR and position keep theirs, as they don't grow with the days.
- **Two days are written `2026-11-03_2026-11-30`** where the name of a range goes, in the address and the API, so links,
  exports and the panels carry them without anything else to pass.
- **The days Google hasn't finished with are drawn only when the dates end on the last final day.** They would not
  follow on from any other.
- **The calendar is our own**, about 100 lines. The common libraries bring a date library and styles that would
  have to be undone.

## Consequences

- Opportunities and Content ideas stay on the last 28 days, which their limits are set for.
- A property with one quiet day shows it as crossed out, though Google simply had nothing to list.
