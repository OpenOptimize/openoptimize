# 0200: Indexing and Core Web Vitals are read through the API, and never asked for

**Status:** accepted (2026-12-31). Refs #437. Builds on
[0094](0094-search-console-figures-are-queried-freely.md), [0195](0195-asking-google-about-each-page.md) to
[0199](0199-core-web-vitals.md).

## Context

The Indexing and Core Web Vitals screens show what Google last said of each page. An AI agent that
looks for what to fix wants the same, and believes what it is given. Two answers are easy to misread:
a page Google was never asked about looks like one that isn't indexed, and a page with no figures
looks like a slow one or a fast one.

## Decision

- **Seven addresses under a site, all of them reads**: how the site stands, its pages, one page and
  its sitemaps for indexing, and the site, its pages and one page for Core Web Vitals. They use the
  same code as the screens, so the two can't differ.
- **Nothing is asked of Google.** Google allows a property 2,000 checks a day, and an agent in a loop
  would use up what the site's own turn needs. Checking is started, and chosen pages are checked, by a
  person in the app.
- **A page is asked for by its address**, not its id, as that is what an agent has: from Search
  Console figures, a link or the person it works for. One that isn't among the site's pages is a 404.
- **Not known is its own answer.** `unknown` is counted apart from not indexed, and `none` (Google has
  no figures) from `unknown` (no answer yet, asked or not). A missing figure is null.
- **Every answer has `notes` in words**, as in 0094: pages not checked, checking that is off or stuck,
  how long a full round takes, pages without figures. The MCP tools put them before the rows.
- **Only an owner's or admin's token can read these**, as in the app.
- **The MCP tools refuse a field they don't know.** A misspelled filter would otherwise give every
  page as an answer to a narrower question.

## Consequences

- An agent can't have a page checked again after a fix. It can say to do that in the app.
- A list has up to 5,000 rows, and the next are asked for with `offset`. Pages can move between two
  parts when a check comes in between.
- What the screens call things is now public: `need`, `status` and `state` keep their values.
