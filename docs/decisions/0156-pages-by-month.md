# 0156: Pages by month use calendar months, shaded against each page's best

**Status:** accepted (2026-12-31). Builds on [0150](0150-reports-are-registered-and-share-one-screen.md).

## Context

The other reports use months of 28 days, so that each has as many weekends. People plan and report by calendar months, and want to see each page's
seasons in one table.

## Decision

- **Calendar months**, 12 unless another number up to 24 is chosen, oldest first. The newest is under way until its last day has come in, and its column says
  "so far".
- **Each row is shaded against its own best month**, so a small page's seasons show as well as a large one's. A month under way, or with days missing,
  is taken to go on at the same pace, for its shade only. The figure drawn is always what came in.
  With fewer than 7 days of it, a month under way isn't shaded, as one good day would pale the rest of the year.
- **For positions, the best has the strongest shade.** It goes by 1 over the position, so 2 and 4 are as far apart as 10 and 20.
- **A month with more than a quarter of its days missing is a dash.** So is the oldest one when figures began too far into it, and it is then left out.
- **Every page has its figures of all its addresses together**, on the days that came in for all of them, as in the other reports.
- **A page's best month and its total go by what is drawn**, so that they agree with the cells and the headline. A month with a dash is in neither.

None of this chooses a brief's terms or changes a score.

## Consequences

February has fewer days than March, and its figures are lower for it. The report shows what each month got, and doesn't correct for that.
