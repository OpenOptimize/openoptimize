# 0227: Several sites through the API, with names and reasons in words

**Status:** accepted (2026-12-31). Refs #430. Builds on [0094](0094-search-console-figures-are-queried-freely.md) and
[0220](0220-all-sites-side-by-side.md) to [0225](0225-across-several-sites.md).

## Decision

- **The API gives what the screens show, from the same functions**, so the two can't disagree. It is read only: groups and moves are made in the app.
- **It has a shape of its own.** The screens' answers hold what only a screen needs, such as each point of a small chart, and change with it. A public answer
  has to stay as it is.
- **Sites come with their names, and reasons in words.** An agent has no screen to look an ID up on, and passes on what it reads. `notes` says what the figures leave out.
- **Only owners and admins can read these**, as with every Search Console figure, and it is who made the token that counts.
- **A token sees the groups its maker sees**, private ones included, as it acts for that person.
- **Sites hidden on someone's screen are still there.** Hiding tidies a screen. It says nothing of what a report should cover.
- **No total without a group.** The notes and the MCP tools say not to add sites up, since two can cover the same pages.
- **Five MCP tools, not one for each route.** Moves are listed and read by one.

## Consequences

- Explicit API dates can reach the latest day counted for any selected site. The default still ends on the
  shared day used by the screen. Each row says when its own figures are incomplete.
- The API skips chart point queries. The Search Console query gives daily points, site by site.
- How a person arranged Overview isn't given, as it is about their screen only.
