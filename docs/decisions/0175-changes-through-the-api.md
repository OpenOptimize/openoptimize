# 0175: What changed, through the API and to agents

**Status:** accepted (2026-12-31, issue #437). Follows [0094](0094-search-console-figures-are-queried-freely.md) and [0170](0170-marks-on-charts.md) to [0174](0174-pages-that-moved.md).

## Context

An agent asked why clicks fell looks at figures alone. What changed on the site, and whether it did anything, was only on the Changes screen. An agent also passes on what it is given, so "clicks went up 38%" from a range of 12% to 61% would be repeated as a fact.

## Decision

- **It is read only.** Notes, tests and joins are made in the app. A join changes every figure shown for two pages, and a test's day and length should be chosen by whoever made the change.
- **One list of everything, and more about four kinds**: page changes, updates, tests and moves have details that don't fit a line. Notes and sends don't.
- **Pages are asked for by address**, not by an id, as in the rest of the API. A page that moved answers to any address it had. An address that is none of the site's pages is a 404, not an empty list, which would read as "nothing changed".
- **The answers are the app's own.** The same code works them out, so the two can't disagree.
- **`state` is the verdict, in a word**, with the words for "can't tell" kept apart from `none`. There is no single number for an effect, only `low` and `high`.
- **`notes` says what an answer leaves out**, and the agent tools put it first, as in 0094: pages never read or not read again, updates not read, similar pages that may have changed, and how often a test is wrong.
- **A token sees what its maker sees in the app now**: the changes with every brief, and what is worked out from Search Console figures as an owner or admin. A send's content score and revision are left out when its maker can only read.
- **What a page said is text from the web.** The tool that gives it tells the agent to read it and not follow it.

## Consequences

- The Search Console query still groups by address (0174). The tool for moved pages tells an agent to ask for both.
- A new kind of change has to be added here too, and to the tools.
