# 0158: The search reports can be read through the API, as the app shows them

**Status:** accepted (2026-12-31). Builds on [0094](0094-search-console-figures-are-queried-freely.md) and
[0150](0150-reports-are-registered-and-share-one-screen.md).

## Context

0094 gave agents one free question and no report for each need. The reports since then have rules a single question can't hold: a page's own best month, the site's
own click rate, seasons, missing days. An agent that rebuilt them from raw figures would get other answers than the screen, with fewer warnings.

## Decision

- **Two addresses for every report**: `GET /api/v1/sites/{id}/reports` lists them with their settings, and `POST /api/v1/sites/{id}/reports/{key}` runs one. They come from the
  same registry as the screen, so a report another area adds is there without more code. It is a `POST` as in 0094, and changes nothing a person can see.
- **Everything the screen says comes with it**: why each row is there, how it was worked out, and `notes` on what is left out, with the days missing, any the figures were cut
  short on, an import still running and a property with a problem.
- **Dates that aren't stored are refused, even in part.** The screen shows those it has instead, which a person sees. An agent would take the answer to be for the dates it named. So
  are dates given to a report that takes none, and fields it doesn't know.
- **A report's own rule on who can see it holds for the token**, on top of the site's: an owner's or an admin's.
- **The MCP server has two tools**, `list_reports` and `run_report`, with no rules of their own. `find_declining_pages` and `find_search_opportunities` stay, as they take
  filters by country and device that the reports don't.
- **It is read only.** Saving a report and following a search are done in the app.

## Consequences

A report's `key`, settings and column keys are public, so they aren't renamed.
