# 0155: Days on a calendar, and weekdays only when they differ by more than chance

**Status:** accepted (2026-12-31). Builds on [0150](0150-reports-are-registered-and-share-one-screen.md).

## Context

People ask which day of the week to publish on, and whether a dip was only a weekend. A line over sixteen months hides both.

## Decision

- **A calendar of every day stored**, with a week to a column and a row for each weekday. A day that hasn't come in is an empty square with an outline,
  never the shade of 0.
- **One shade, stronger with the figure.** The strongest stands for the day that 1 in 20 are above, so that one odd day doesn't make all the others pale. The
  legend gives its figure.
- **Averages are over whole weeks**, the last 13 unless another number is chosen. Each needs at least 4 of every weekday, and only days that have come
  in are counted.
- **A weekday is only named as the busiest when it is above the quietest by more than chance**: at least 4 times the ups and downs any count has. With 7 days to
  choose from, one is always on top, and on a small site that says nothing. That is more than the 3 used for two months, as the most and the fewest of 7
  are further apart by chance than any two. About 1 page in 1,000 without a pattern gets past it. The same rule decides whether a page's row is shaded.

None of this chooses a brief's terms or changes a score.

## Consequences

A site with a few clicks a day mostly hears that no day stands out, which is the honest answer. The days are Google's, which are in Pacific time, so a
site far from there has a little of each day in the one beside it.
