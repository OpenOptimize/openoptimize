# 0150: Reports are registered, and share one screen

**Status:** accepted (2026-12-31). Builds on [0094](0094-search-console-figures-are-queried-freely.md),
[0110](0110-a-sites-pages.md), [0114](0114-opportunities.md) and [0115](0115-content-ideas.md).

## Context

Search Console's figures are stored in full, but someone has to know which question to ask of them. A site needs ready-made
answers: many of them, from several parts of the app, that all look and behave alike.

## Decision

- **A report is one entry in a registry.** An app adds its own in a `site_reports.py`, which is found when the app starts.
  The entry gives its title, its settings and the function that works it out. The API and the screen draw whatever that
  returns, so a new report needs no route and no screen.
- **Every report says the same things:** a headline figure with one sentence, its rows, how it was worked out, and what it leaves
  out. A row has its page, so it can lead to **Optimize**. A figure that isn't known is blank, never 0.
- **A report can say who may see it, and whether it needs Search Console.** Those here need it, and are for owners and admins as its
  figures are.
- **A card is asked for on its own**, two at a time, for the last 28 days. A slow report holds up only its own card.
- **While an import has read too few of the days asked for, a card says its figures are still coming in.** An import lists its days before it
  reads what was searched on them, and a report would say it found nothing. More than a quarter of the days missing is too few.
- **A saved report is a name for a report's settings and dates**, for everyone who can see that report. It keeps no figures, so opening
  it always shows today's. A setting that no longer exists is dropped, and one missing takes its usual value.
- **Close to the top lists searches.** Opportunities asks the same rule of pages, and
  both call the same code for the rule, for the site's own CTR and for the clicks it could bring. The positions and the fewest impressions start
  as the site's own limits, so changing them in the site's settings changes both.
- **The position to reach is a setting, and 3 to begin with**, as in Opportunities. The CTR there is the site's own, with the same least
  figures: 1,000 impressions and 20 clicks. Without them nothing is estimated and the list goes by impressions. A search
  already at that position or higher has no estimate.
- **The floor of 100 impressions isn't lowered for a small site without saying so.** When no search meets it, the report says so and
  offers the searches with at least 10, if there are any.
- **Searches with an operator, such as `site:`, are left out.** They are someone looking at the site, not for it.

None of this chooses a brief's terms or changes a score.

## Consequences

The estimate adds up searches as if all of them moved at once, which none will. The card says it is an estimate and what it assumes.

A report works out all its rows before it shows a page of them. On 16 months of made-up figures for a large site, with 6 million rows
of searches, that is a few seconds for every date held and under two for 28 days.
