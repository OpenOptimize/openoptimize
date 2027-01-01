# 0184: Bing in the public API, the MCP server and alerts

`GET /api/v1/sites/{id}/bing` and the MCP tool `get_bing_data` read a site's stored Bing figures:
`what` is totals, queries, pages, crawl, issues or links. Read only, for tokens made by owners and
admins, as Search Console's are ([0094](0094-search-console-figures-are-queried-freely.md)).

- **One endpoint, not a query language.** Bing splits its figures almost no way, so there is
  nothing to combine.
- **Caveats travel with the figures** in `notes`: web only, by week, days missing, more than the
  site, and anything keeping new figures out.
- **Not in it yet:** comparisons with another period, one query's pages and one page's queries,
  the links' sources and anchor text, sitemaps, and beside Google.

## Alerts

Two checks, on the alerts registry ([0210](0210-alerts-engine.md)):

- **Clicks from Bing fell:** the last 14 days against the 14 before, by at least 20% and 20
  clicks (both can be changed per site). It needs a total for all 28 days, so where Bing gives
  totals by week it says it can't tell. An open one is over at half the limits.
- **Bing figures stopped:** whatever the site's settings already warn of: no key left, a failed
  import or a stuck one.

A day counts once Bing has given totals after it ended in the zone Bing dates its days in
(US Pacific), since a day still running may be short. There is no check of crawling yet.
