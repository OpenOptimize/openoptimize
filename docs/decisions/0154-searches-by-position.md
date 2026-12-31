# 0154: Searches by position counts each search once in each column

**Status:** accepted (2026-12-31). Builds on [0150](0150-reports-are-registered-and-share-one-screen.md) and
[0153](0153-rising-steady-new-and-lost.md).

## Context

How many searches a site appears for, and how far up, is one of the first things people ask of it. Counting by day and adding the days up would count
the same search many times.

## Decision

- **Each search is counted once in a column, at its average position over those days**, weighted by impressions as Google does it. The groups are the
  ones the Search Console screen has: 1 to 3, 4 to 10, 11 to 20, and 21 and lower.
- **A column is 28 days, or a week, back over everything stored.** More days turn up more searches, so columns are always as long as each other. The
  days left over at the start are left out. A week is from Monday to Sunday, so a week that is over stays as it is.
- **A column with more than a quarter of its days missing is a gap**, and one with fewer missing says so. A gap is never drawn as a fall.
- **The table is the searches of the last 28 days** with the position each had in the 28 before, so it always comes to the last column of 28 days.
  A property's own figures and its figures by page don't come to the same, so which of them is used is decided once, over everything stored.
  By page, a search is counted once for each page shown, and the report says so.
- **Searches with an operator, such as `site:`, are left out.** They are people checking the site.
- **What a report draws above its table is asked for by itself**, at `/reports/{key}/chart`. It looks over everything stored, and is the same for
  every page and order of the table.
- **Counts are kept once made** (`SearchCount`), as each takes seconds on a large site. Each is kept with a mark made from what it was counted from:
  which properties and addresses are part of the site, and when every one of its days was imported. When the mark is another one by now, it is
  counted again. They are made from the figures, so an export leaves them out. Only counts with the usual fewest impressions are kept.

None of this chooses a brief's terms or changes a score.

## Consequences

Google leaves out rare searches, so the site always appears for more than are counted. The report says so.

Sixteen months of a large site take 5 to 7 seconds to count the first time, on a busy machine, and a tenth of a second after that. The 28 days
move along each day, so those are counted once a day. The table doesn't wait for them.
