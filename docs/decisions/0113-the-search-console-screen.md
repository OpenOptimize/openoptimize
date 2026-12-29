# 0113: The Search Console screen asks what the API asks

**Status:** accepted (2026-12-29). Builds on [0093](0093-every-split-search-console-gives.md),
[0094](0094-search-console-figures-are-queried-freely.md) and [0110](0110-a-sites-pages.md).

## Context

Everything Search Console gives has been imported, and only the public API could show it. People know Google's own
report, so this screen follows it: one chart over one table, with Google's names for things.

## Decision

- **`query.py` answers the screen**, as it does the API and agents. `performance.py` only turns what is chosen into
  questions, so the two can't give different totals. The chart adds up the rows the total is made of.
- **A kind of search is offered once the site has had any figures for it, on any date.** The menu then doesn't change
  with the dates. Web is always there.
- **Generative AI is listed under the kind it is part of**, and never added to it.
- **No queries are shown for generative AI, multimodal, Discover or Google News**, even where Google's API sends some. Its
  own report shows none, and a list nobody can check there would only raise doubts.
- **Dates end on the last final day of web search, for every kind.** Google doesn't list a day with nothing on it, so a kind
  with few figures would otherwise show an old month as the last 28 days. Such a day counts as nought. A day known to be
  missing is a gap, and so is one no import ever asked about ([0117](0117-search-console-answers-are-never-quietly-wrong.md)).
  A split Google refuses reads as one it hasn't given, never as nought.
- **While an import runs, a kind other than web starts at the first day held.** What isn't in yet must not pass for nought.
- **Days Google may still change are drawn dotted, on the end of the line.** They are in no total and have nothing beside them. They
  are left out with a country or device chosen, as Google doesn't split them, when the line is by the week, and when they
  would be counted another way than the rest.
- **How far down a query came is by its average position, to the nearest whole place**, so 3.4 is in the top 3.
- **Growing and declining go by clicks gained or lost**, not per cent, which puts a page going from 1 click to 3 first.
- **A query leads to the page that got the most from it**, so it has the same next step as that page.
- **16 months is 487 days**, which is as long as Google keeps. "All dates" is offered when more or less than that is held.
- **Countries are exported as two-letter codes.** The browser names them on the screen, and the server has no list of names.

## Consequences

Figures by page or query can add up to less than the total, and the screen says so. A split Google gives apart, such as queries by
country and device together, comes in later than the rest, and until then the screen says it isn't there.
