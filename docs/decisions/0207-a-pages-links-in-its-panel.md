# 0207: A page's links in its panel

**Status:** accepted (2026-12-31, issue #73). Builds on [0205](0205-links-between-a-sites-pages.md).

## Decision

- **A page's panel lists both directions:** the pages that link to it and what it links to, each with
  the words used. Links in the text come first, and one only in a menu or footer says so.
- **Broken and redirected links come first** among the links on the page, as those need fixing.
- **A broken link counts for no page,** and a page's link to itself is left out.
- **Unknown is not zero.** Before the page is read its own links are "not known", and while part of
  the site is unread the list says how many pages it rests on.
- Ten of each show, the rest on request.

## Consequences

- The answer is worked out from all of the site's links on each opening, as nothing about where a
  link leads is stored.
