# 0116: Overview gathers what the other site screens show

**Status:** accepted (2026-12-29). What it says of All sites is superseded by [0220](0220-all-sites-side-by-side.md), and of four small charts by [0226](0226-overview-one-chart-and-your-own-boxes.md). Builds on [0110](0110-a-sites-pages.md), [0113](0113-the-search-console-screen.md) and
[0114](0114-opportunities.md).

## Decision

- **A site opens on Overview.** It has nothing of its own: every list is asked of the screen it leads to, with the same
  dates, so the two can't disagree. That is several requests instead of one, and each fills in as it arrives.
- **Four small charts, not one.** Search Console has one chart to compare figures in. Here the question is only whether each is
  going up or down.
- **Pages to work on always covers the last 28 days**, as Opportunities does, and says so when other dates are chosen.
- **Gaining and losing clicks need a comparison**, and are left out without one.
- **Without figures it shows pages found and scored.** People who can't see Search Console figures get the same.
- **All sites asks for each site on its own** (`GET /sites/{id}/summary`), so one slow site doesn't hold up the rest.
  Sites are never added up: two can share a property.
