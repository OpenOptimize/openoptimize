# 0115: Content ideas are searches no page of the site is about

**Status:** accepted (2026-12-29). Builds on [0111](0111-target-keywords.md) and [0114](0114-opportunities.md).

## Context

Google shows a site for searches it has no page for, usually far down and with whichever page is nearest. Those are
subjects Google already connects with the site.

## Decision

- **An idea is a search with an average position below 20 and at least 10 impressions over the last 28 final days**, for the site
  as a whole. A search two pages were shown for is counted as Search Console counts it, not once for each.
- **It is left out when one page has all its words that say something**, in its title, address and target keyword together. Word order
  and small words such as "how to" don't matter. Words spread over two pages don't count. This is plain word matching: a page
  that covers the subject in other words is still missed, which is what **Dismiss** is for.
- **Single words and searches with operators are left out**, as neither says what a page would be about. So is
  anything longer than a brief's keyword can be.
- **Spellings that differ only by capitals or spaces are one idea.** Google already does this for nearly all of them, so the limits are
  applied before they are joined.
- **The brief belongs to the site and its main country, and to no page.** One the site already has for the same words is opened instead.
- **Several are built as pages are in 0114:** all or none, after the cost is agreed, behind those asked for on their own.
- **A dismissed idea is kept by its words**, so it stays dismissed when its figures change.

This picks subjects, not terms: it has no part in what a brief contains or in a score.

## Consequences

Google leaves rare searches out, so the list is never complete, and the screen says so.
