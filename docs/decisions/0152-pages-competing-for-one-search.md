# 0152: Pages compete for a search when Google changes which one it puts first

**Status:** accepted (2026-12-31). Builds on [0150](0150-reports-are-registered-and-share-one-screen.md).

## Context

Google shows several of a site's pages for many searches, and that is usually fine: two pages high on the first page are better than one. A
list of every such search sends people to merge pages that were doing no harm. What does cost clicks is Google putting one page first this
week and another the next, as neither builds up.

Search Console gives a search's figures for each page and day. It doesn't say which pages were in the same results.

## Decision

- **A page counts when it has a real share:** 20% or more of the times the site's pages were shown for the search. The search has to be shown at
  least as often as the site's limit (100 to begin with). Several addresses of one page are one page.
- **The page that leads a day is the one shown most that day**, then the one placed higher. The row's panel draws the days each one led.
- **Pages take turns when the leading one led fewer than 80% of days and others led at least 3.** These are what the report lists.
- **The rest are harmless, and it says why.** In this order:
  1. All at the top: every page averages position 3 or higher.
  2. One for each country: 80% of each page's impressions are in countries where it is the page shown most.
  3. Settled on one: one page led 80% of days, whether it has a real share or not.
  4. Shown together: in at least half of the results the search was in, there were two of the pages. The site is counted once for a
     result and each page once, so the pages' impressions less the search's own, shared over one less than the number of pages, is the fewest
     results that can have had two.
- **With too few days it says it can't tell.** That is when the others led fewer than 3 and it isn't settled, or when more than a quarter of
  the days haven't come in for one of the pages. A day missing for one page is never counted as led by another.
- **The figure at stake is the clicks these searches get now.** What one page would gain by itself can't be known, so it isn't estimated.
- **Searches with an operator, such as `site:`, are left out.** They are people checking the site.

None of this chooses a brief's terms or changes a score.

## Consequences

"Shown together" needs a property that covers exactly what the site does. For any other, Google's figures are only by page. Those pages are
listed as taking turns, and the report says so.

Search Console leaves out rare searches, so a search split between pages can be missing.

Sixteen months of a large site take about 13 seconds to add up, as each day of each search has to be looked at. The card uses the dates
chosen, which are 28 days to begin with.
