# 0197: What makes a page need attention

**Status:** accepted (2026-12-31). Follows [0196](0196-the-indexing-screen.md).

## Decision

- **Six things, each worked out when asked for** from what is already kept: dropped out, new and not indexed, in the sitemap and not indexed, another address
  picked, clicks but not in the sitemap, and not crawled for 90 days. A page can count for more than one. Nothing is guessed: a page Google hasn't answered for counts for
  none of those that need its answer.
- **Dropped out means Google said indexed and later said not.** The date is when that was first seen, the last time it happened. It stops counting once the page is back.
  A page that moved starts again, as Google had only the old address.
- **A page is new for 90 days from when it was first found, and has 14 to be indexed.** The pages a site listed on its first day aren't new, as nothing says when they were made: when each site
  came to list a page is kept (`SitePage.listed`), as sites can share pages. One that leaves the list and comes back is as old as it was.
  The pages of a sitemap that only turned up later do count as new, and the guide says so. All of them
  still count as in the sitemap and not indexed.
- **Another address counts only when the page didn't ask for it.** A page that names the address Google shows as its main one is working as meant, and so is one that redirects.
- **Which pages a sitemap has is a mark on the site's own list** (`SitePage.in_sitemap`), written when pages are found. That list also holds pasted pages and pages with clicks, so being on it
  isn't enough. Sitemaps count in full, paths the site leaves out too. When a sitemap can't be read, a page in none of the others keeps the mark it had. A site with no
  sitemap has no marks, and neither has one whose pages were last found before this.
- **Not crawled is as of Google's last answer.** It may have been back since, so a page last asked about long ago isn't called stale for that.
- **What can't be counted is a dash that says why, never a zero.** When some pages are known and others can't be told, it is "3+". What counts no pages isn't shown.

## Consequences

- A site's marks appear the next time its pages are found.
- Pages that come from Search Console between two reads of the sitemap can't be told until the next. A sitemap that lists an old address leading to a page counts as having it.
- An address Google picked is compared by letters, as elsewhere, so http and https are the same.
