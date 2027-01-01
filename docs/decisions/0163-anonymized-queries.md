# 0163: Searches Google counts and doesn't name

**Status:** accepted (2026-12-31). Builds on [0093](0093-every-split-search-console-gives.md),
[0117](0117-search-console-answers-are-never-quietly-wrong.md) and [0160](0160-filters-every-site-screen-shares.md). Refs #437.

## Context

Google counts rare searches in its totals but leaves them out of every list of queries. A site can have a large part of
its clicks behind them. Anyone reading a list of queries needs to know how much of the whole it covers. A day we never imported
in full looks the same: a total with fewer named searches than it should have. Calling that "anonymized" would be wrong.

## Decision

- **Anonymized is the total less the searches Google named**, for clicks and for impressions, each as a share of the total. It has no position or
  CTR, because nothing is known of those searches but how many there were.
- **Only days with both halves in full are measured.** A day with either one missing, or for which Google gave only the top
  rows, is left out of both, breaks the line, and is counted under the chart with its reason.
- **Both halves are counted the same way.** The site's own total is set against its own queries, and a day that has only one is left out. Where that leaves no
  day, or another property of the site has a day its own lacks, both are counted by page, and the screen says so. They are never mixed, because a search that shows two pages counts once one way and twice the other.
- **The page list is always counted by page**, so its figures can add up to more than the site's.
- **The named searches come from the split by query and country**, the fullest one that is kept.
- **A filter on queries gives no answer, and says why:** it only finds searches with a name. A country or a device works for the site's own
  figures. For pages, Google leaves anonymized queries out as soon as one is chosen ([0088](0088-page-totals-are-asked-for-alone.md)), so there it says why there is no answer.
- **It is compared with the period before only when every day of both is measured.**
- **The screen says what the share means in numbers**: how much of the total the lists of queries cover. It gives no grade, because no level
  of anonymized queries is right or wrong.
- **It is worked out when asked for.** Nothing new is stored.

## Consequences

- Past 100 days the chart is by week. A week is drawn from the days of it that can be measured, and breaks the line only without any.
- If Google names slightly more than its own total, anonymized is 0 and not less.
- A page's anonymized queries can't be named here either. Pressing a page finds it in the list of pages, where its panel has the searches Google does
  name. Filters on figures are cleared on the way, because they could leave out the page itself.
- Splitting the named searches by country can itself lose a few rare ones, so the share can be slightly higher than with
  queries alone. Only a real account can show by how much.
