# 0220: Every site on one screen, counted ahead

**Status:** accepted (2026-12-31). Supersedes what [0116](0116-overview.md) says of All sites. Follows
[0113](0113-the-search-console-screen.md), [0117](0117-search-console-answers-are-never-quietly-wrong.md) and [0118](0118-any-dates.md).

## Context

All sites asked for each site on its own. With twenty sites that is twenty questions of the biggest tables here, each ending on a different day,
so no two rows were about the same dates. It could not sort by what fell, as no answer knew of the others.

## Decision

- **The worker adds up each site's days ahead of time** (`portfolio.CountedDay`), and the screen only sums days. Any dates can be asked for, not
  just a few with names. With 100 made-up sites, 16 months of days and 5,300 pages it answers in 0.1 to 0.3 seconds.
- **There is still one way to count.** Every day is added up by `googledata.figures`: by page, and beside it as each property that could stand for the
  whole site has it. Which of the two is used for some dates is chosen by the same rule as on the site's own screens. A test holds both to
  what `googledata.query` answers.
- **Only what changed is counted again:** days whose figures came in since, or the whole site when what it covers or its properties change. A site counted for the first time, or after such
  a change, says **Adding up…** until then, never a figure of what it was. One with only new days keeps the days it has. The worker looks every few minutes and when someone opens the screen. It has a thread
  of its own for this (`WORKER_COUNT_THREADS`), so a long import doesn't hold it up.
- **All sites share one set of dates.** They end on the newest day that at least half of the sites have, leaving out those more than ten days behind. One
  that Google is early with doesn't make the rest look short, and one that stopped doesn't hold them back.
- **A change is only given when every day of both dates is known.** Otherwise the row says why: its figures stop, start too late, or have days missing. So
  a stopped import never leads **Biggest fall**. A day without figures counts as quiet only if Google was asked for it at least five days
  after, when it has always finished (`figures.SETTLED`).
- **Biggest fall is clicks lost, not percent.** A site going from 4 clicks to 1 has lost less than one going from 3,000 to 2,500.
  It is offered only when both dates have the same length.
- **Pins and hidden sites are each person's own.** Nobody else's screen changes. A search by name finds a hidden site.
- **Figures are for owners and admins,** as everywhere ([0071](0071-search-console-figures.md)). Others who see the workspace's briefs get the sites
  without figures.
- **Sites are not added up here.** One can be part of another, so a total needs a rule for that ([0221](0221-groups-of-sites.md)).
- **The counted days are not in a workspace's export.** They can be made again from the figures, which are.

## Consequences

- About 1,000 small rows are kept for each site with 16 months of figures, and twice that if several properties could stand for it.
- A change to how figures count has to raise `VERSION` in `portfolio/counting.py`, so that every site is counted again.
- A site with two properties, one of them with few clicks, can have no change on its newest days: whether that one was quiet or is only late is known after five.
- New figures can take a few minutes to reach this screen when nobody is looking. A site's own screens have them at once.
