# 0184: One read of Bing in the public API and MCP server

`GET /api/v1/sites/{id}/bing` and the MCP tool `get_bing_data` read a site's stored Bing figures:
`what` is totals, queries, pages, crawl, issues or links. Read only, for tokens made by owners and
admins, as Search Console's are ([0094](0094-search-console-figures-are-queried-freely.md)).

- **One endpoint, not a query language.** Bing splits its figures almost no way, so there is
  nothing to combine.
- **Caveats travel with the figures** in `notes`: web only, by week, days missing, more than the
  site, and anything keeping new figures out.
- **Not in it yet:** comparisons with another period, one query's pages and one page's queries,
  the links' sources and anchor text, sitemaps, and beside Google.
- **Alerts have no Bing check yet.** The alerts registry wasn't on `main` when this was written.
  The warning a check would raise is `bing.state.warning`.
