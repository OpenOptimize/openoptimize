# 0226: Overview has one chart for every source, and each person's own boxes

**Status:** accepted (2026-12-31). Refs #437. Changes what [0116](0116-overview.md) says of four small charts. The rest of it stands.

## Context

Overview had a chart each for clicks, impressions, CTR and position. Figures from Google Analytics and Bing are coming, and a chart for each of
theirs would make a long page of small charts. People also look for different things here, and someone who never uses a box still scrolls past it.

## Decision

- **One chart, with a tile for each figure**, as on the Search Console screen. A tile turns its line on or off. Clicks and impressions are on to begin with.
- **Every line keeps its own scale.** Visits and clicks are counted in different ways by different companies, so they are never added up or put on one scale. With one or two lines the
  scales are at the sides. With more, the pointer or the arrow keys read them.
- **A source is named once there is more than one**: on its tile, at the side, in the tooltip, for screen readers and in a picture of the chart.
- **At most four lines at once**, as that is how many colors can be told apart. A fifth takes the place of the one that has been on longest.
- **A day a source has nothing for is a gap**, never zero. Lines are matched by date.
- **Each person chooses which boxes show, and their order.** It is theirs alone, and the same on every site, as nobody wants to arrange twenty. A box that is off asks
  the server for nothing. The four small charts are still there, as a box that starts off.
- **Going back to the usual boxes keeps nothing**, so a better usual arrangement later reaches everyone who never chose. A box added later comes after the one it usually follows.
- **Not tabs.** Everything someone chose is on one page.

## Adding a source

1. Ask for its figures over the same dates in `Overview.tsx`, once the site has that source. Its points must be as many days each as Search Console's: over a long time each point is a week.
2. Turn them into a line with `countLine` (`frontend/src/components/site/chartLines.ts`) and pass it to `PerformanceChart` as `others`. Tiles, scales, colors, tooltip and picture follow.
3. For a list of its own, add a line to `BOXES` in `frontend/src/lib/overview-boxes.ts` and its part to `box` in `Overview.tsx`. The server needs no change.

Only Search Console is there today. A made-up second source is tested in `frontend/test/lines.test.ts`.

## Consequences

- One chart shows less at a glance than four: CTR and position are figures until their lines are turned on.
- Which lines are on isn't kept from visit to visit.

## Dates with nothing known

When none of the chosen days ever came in, the chart, the lists and each figure are left out and the screen says there are no figures for these dates. A total of 0 would say that nobody came. When the days compared with are the unknown ones, there is no comparison, as a rise from nothing known is not a rise. The server decides both, so Search Console's own screen says the same.
