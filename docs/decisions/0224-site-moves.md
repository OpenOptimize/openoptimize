# 0224: A site that moved

**Status:** accepted (2026-12-31). Follows [0220](0220-all-sites-side-by-side.md) and [0221](0221-groups-of-sites.md).

## Context

After a move to a new address one site falls and another rises, and neither says whether the move worked. People want the two together, and to know which pages were left behind.

## Decision

- **A move is two sites and a day.** Both are sites here already, each with its own properties. A site can move to several, or take over from several. Sites
  that share pages can't be a move, as clicks would be counted twice. If they come to share pages later, no figures are shown and the screen says why.
- **The newest days since the move, at most 28, are compared with the same weekdays just before it.** They go back by whole weeks, to the first that ends before the move. The same
  dates a year earlier are given beside it, so a season isn't taken for a loss.
- **An old page is matched by its redirect first,** as last read: it was taken over by a page of the new site, or is marked with an address there. Then by
  the same path under the new site's home address, with or without a slash at the end. Titles and text are never compared: a guess would hide a page that was lost.
- **Only old pages Google showed just before the move are listed.** The rest had nothing to lose.
- **An inner page sent to the new home page isn't across.** Google often treats such a redirect as a missing page
  ([Google's advice on site moves](https://developers.google.com/search/docs/crawling-indexing/site-move-with-url-changes)). The home page's clicks aren't counted for it.
- **Old addresses with the same new page are one row,** so its clicks are counted once.
- **Nothing is fetched for this.** Reading the old site's pages is already its own action. Pages with no match that haven't been read since the move are counted and said.
- **For owners and admins,** as all Search Console figures are (0071).

## Consequences

- Clicks an old page already lost before the move, or that a new page wins for new searches, are part of its row. It says how a page did, not why.
- A move is in the workspace's export, and goes when either site is deleted.
