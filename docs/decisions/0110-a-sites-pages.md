# 0110: A site has its own place in the menu, starting with its pages

**Status:** accepted (2026-12-29). Builds on [0053](0053-sites-scopes-and-markets.md),
[0059](0059-site-index.md) and [0094](0094-search-console-figures-are-queried-freely.md).

## Context

A site's pages and figures were stored, but the only way to see them was to ask through the API.
Someone deciding which page to work on next had to go back to Search Console.

## Decision

- **The site's name heads its screens in the menu and is the way to change site.** Briefs stays
  first, and is where the app opens. Only screens that exist are listed. The site last looked at
  is kept in the browser. With one site there is no list of sites to pass through.
- **Pages is one table for everyone who can see every brief.** Search Console figures are still only
  for owners and admins ([0071](0071-search-console-figures.md)). For anyone else the columns, filters
  and comparison are not there, rather than empty.
- **The server searches, sorts, filters and pages**, from figures added up when asked for. All of a
  site's pages are read each time: about a second for 5,000. Nothing is stored a second time, so
  nothing can fall out of step with an import.
- **A page has the figures of every address it is known by.** A search that showed two of them counts once.
- **Only dates the figures can answer are offered**: a comparison appears once the whole
  earlier period is held. Last year is 364 days back, so weekdays line up.
- **A change is a number**, not a percentage: "up 3 clicks" is not "up 300%". An arrow up is always
  better, so a position going from 12 to 9 points up.
- **A missing day is a gap in a chart**, never a nought, and the days are named above the table.
- **A long period is drawn by the week**, counted back from the newest day so the last is whole.
- **The next step is Optimise or Continue.** Continue opens the brief for the page. Optimise says the
  most it can cost, makes one, and brings the live page in when the brief first opens. A draft
  someone has already typed in is never replaced.
- **A site's own icon is not fetched.** Asking the site, or a service that keeps them, would tell someone
  which sites a workspace looks after. Its initial is shown.

## Consequences

A site of hundreds of thousands of pages will feel this. The figures would then need adding up as they
come in.
