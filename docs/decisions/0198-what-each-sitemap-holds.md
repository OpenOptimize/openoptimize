# 0198: What each sitemap holds against what is indexed

**Status:** accepted (2026-12-31). Follows [0195](0195-asking-google-about-each-page.md) and [0196](0196-the-indexing-screen.md).

## Context

Search Console's API [lists a property's sitemaps](https://developers.google.com/webmaster-tools/v1/sitemaps/list), when Google last read each, and how many errors,
warnings and pages it found. Its count of indexed pages is [marked as not to be used](https://developers.google.com/webmaster-tools/v1/sitemaps), and it doesn't say what an error is.

## Decision

- **The list is Google's, and the pages are read from the file.** Each sitemap is read by the reader that finds a site's pages, with its limits and guards, and its
  addresses are matched to the site's pages. Indexed, not indexed and not checked are those pages by Google's last answer for each.
- **Once a day while checking is on, or when someone asks.** The files read longest ago come first, for up to ten minutes, so a site with thousands gets through them over days.
- **It follows robots.txt when the site does,** as finding pages does.
- **A file that can't be read is a dash that says why.** One read before keeps its pages, with the day they are from. A property that doesn't answer keeps its sitemaps, and an index Google won't tell of keeps those it had.
- **Someone's own check goes first.** Reading stops between two files when one waits, and goes on after it.
- **An index counts each page once,** though two of its sitemaps can hold it. "Pages listed" adds them up, as Google does.
- **Addresses that aren't among the site's pages are counted, not kept.** Pages is where they are added.
- **What an error is, and adding or removing a sitemap, is a link to Search Console.** The app asks only to read.

## Consequences

- Only XML sitemaps are read. Feeds and plain lists show what Google says of them.
- Google's count and ours can differ: it may have read an older copy.
- Not checked with a real account: how Google fills in `contents` for an index, and whether a sitemap in one is listed on its own too. Both are handled.
