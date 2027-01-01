# 0206: The internal links report

**Status:** accepted (2026-12-31, issue #73). Builds on [0205](0205-links-between-a-sites-pages.md) and
[0150](0150-reports-are-registered-and-share-one-screen.md).

## Decision

- **One report, with the view as a setting:** no links in the text, few links and seen in search, broken
  links, links through a redirect, far from the home page, words used to link, and most linked. Each
  view can be saved under its own name.
- **A link count is a count of other pages,** so ten links from one page are one.
- **"No links" and "few links" mean links in the text,** as a menu entry on every page says nothing about
  what the writing points to. The row says when only menus link to a page.
- **Few is 1 or 2 pages and far is 4 or more clicks,** both settings. Few lists only pages Google showed,
  when there are Search Console figures.
- **Sorted by impressions,** then by the other columns on request. "Most linked" sorts by links.
- **Broken and redirected links are one row for each page holding one,** as that page is where it is fixed.
- **It doesn't need Search Console.** Without it there are no impression or click columns. With it, a page
  Google has nothing on shows 0, as on the Pages screen.
- **A report that needs no Search Console leads to the site's pages without it:** a row's page is matched
  by its own address when Google never gave one.
- It says how many pages were read, and how many linked addresses weren't checked.

## Consequences

- The graph is worked out on each opening, from all the site's links.
- Words used to link are those of links in the text, not menu labels.

## In the public API and MCP server

Read only, for owners and admins: this report, one page's links, and the pages that should link to it,
by the same code as the screens. A page is named by its address. Two MCP tools. Not there: a draft's own
list, and saved report settings.
