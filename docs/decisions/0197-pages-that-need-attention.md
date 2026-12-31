# 0197: What makes a page need attention

**Status:** accepted (2026-12-31). Follows [0196](0196-the-indexing-screen.md).

## Decision

- **Six things, each worked out when asked for** from what is already kept: dropped out, new and not indexed, in the sitemap and not indexed, another address
  picked, clicks but not in the sitemap, and not crawled for 90 days. A page can count for more than one. Nothing is guessed: a page Google hasn't answered for counts for
  none of those that need its answer.
- **Dropped out means Google said indexed and later said not.** The date is when that was first seen, the last time it happened. It stops counting once the page is back.
- **A page is new for 90 days from when it was first found, and has 14 to be indexed.** The pages found on a site's first day aren't new, as nothing says when they were made. They
  still count as in the sitemap and not indexed.
- **Another address counts only when the page didn't ask for it.** A page that names the address Google shows as its main one is working as meant.
- **Which pages a sitemap has is a mark on the site's own list** (`SitePage.in_sitemap`), written when pages are found. That list also holds pasted pages and pages with clicks, so being on it
  isn't enough. Sitemaps count in full, paths the site leaves out too. When a sitemap can't be read, a page in none of the others keeps the mark it had. A site with no
  sitemap has no marks, and neither has one whose pages were last found before this.
- **What can't be counted is a dash that says why, never a zero.** What counts no pages isn't shown.

## Consequences

- A site's marks appear the next time its pages are found.
- An address Google picked is compared by letters, as elsewhere, so http and https are the same.
