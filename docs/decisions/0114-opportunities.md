# 0114: Opportunities are two rules over the site's own figures

**Status:** accepted (2026-12-29). Builds on [0094](0094-search-console-figures-are-queried-freely.md),
[0110](0110-a-sites-pages.md), [0111](0111-target-keywords.md) and [0112](0112-scoring-live-pages.md).

## Context

A list of every page doesn't say where to start. Search Console's figures do, but only once someone has decided what
counts as a fall, and as close enough to be worth a push.

## Decision

- **Two rules, over the last 28 final days and the 28 before.** Each is written once, in
  `googledata/opportunities.py`, and the screen, the panel and anything added later ask it.
- **Losing clicks:** down by at least 20% of the page's own clicks, and by at least 5% of the site's, where that share is
  never taken as fewer than 5 clicks or more than 10. A fixed number would list half of a large site and nothing of a small one.
- **Close to the top:** an average position of 4 to 20 for the whole page, with at least 100 impressions.
- **The limits are the site's own to change**, under **Edit** in its settings. Only those changed are stored.
- **A missing day is never a fall.** A day missing from either period is left out of both before clicks lost are counted.
  The figures on the screen still show all that is held, and say what is missing.
- **Potential clicks is the larger of two numbers, never their sum:** what the page lost, and what its target keyword would
  bring at position 3. The second is the keyword's impressions × the site's own CTR at position 3, less the clicks it gets now. A page that fell is
  often shown lower for its keyword, so adding them would count the same clicks twice.
- **The site's own CTR, or none.** It needs 1,000 impressions and 20 clicks at positions 2.5 to 3.5. Below that no
  estimate is shown and the list goes by impressions. A published average would be wrong for most sites, and couldn't be explained.
- **A page is dismissed until it is brought back**, in that site only. It stays in **Pages**.
- **Briefs for several pages are built after those asked for one at a time**, and don't count towards the limit on
  briefs being built at once. All of them are queued or none, once the person has agreed to the most they can cost.
- **Pages can be assigned to a guest**, which gives them the briefs. Other people in the workspace can already see every
  brief, so **Assign** is only shown when there are guests.
- **Opportunities is for owners and admins**, as Search Console figures are.

The fixed questions an agent can ask, in [0094](0094-search-console-figures-are-queried-freely.md), take their own limits with
each call. They answer "what changed", and are looser on purpose. This list answers "what should we do next".

None of this chooses a brief's terms or changes a score.

## Consequences

A small site may have no estimates for a long time. The list still works, in order of impressions.
