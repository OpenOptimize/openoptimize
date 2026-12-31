# 0225: Searches and pages across several sites

**Status:** accepted (2026-12-31). Follows [0220](0220-all-sites-side-by-side.md) and [0221](0221-groups-of-sites.md).

## Context

When something changes at Google, it often changes for every site of a client or a brand. Looking at one site at a time hides that. And two sites of
the same owner can be in each other's way for a search, which neither site's own figures show.

## Decision

- **Clicks are added up over all the sites, then sorted by how much they changed.** A search that fell in one site and rose as much in another didn't
  change. Each row opens to its sites and says in how many of them it went the same way.
- **Every site is counted by page,** never one by its property and the next by its pages, as the two give different numbers. So a total here can
  differ a little from a site's own.
- **A site that shares pages with another, or lacks some of the days, is left out and named,** by the rule for a group's total (0221).
- **Only two periods of the same length are compared.** More days have more clicks.
- **Two sites compete for a search in a country** when it was shown at least 100 times there for the sites together, and each of them has 20% or more of
  that. Sites with less still count in the total the share is of. These are the limits a site's own pages are judged by. A site for each country isn't in the other's way, so countries are never added up.
- **Searches where all of those sites average position 3 or better are only counted.** Two of the best places are worth keeping.
- **Searches with an operator, such as `site:`, don't compete.** They are people checking on a site.
- **No clicks to win are estimated.** What one site would get without the other can't be known.
- **For owners and admins,** as all Search Console figures are (0071). Hidden sites are left out, except in a group.

## Consequences

- Google leaves rare searches out of its figures, so a search can be missing or its clicks too low. The screen says so.
- Clicks are added up for every search first, and the other figures only for the rows shown. A hundred sites, twenty of them with 3,000 searches a day,
  take about five seconds for 28 days beside 28. Competing takes longer the more searches the sites
  share: about ten seconds when twenty sites share the same 3,000. After 25 seconds it stops and asks for fewer days or sites.
