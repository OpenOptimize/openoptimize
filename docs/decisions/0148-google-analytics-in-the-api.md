# 0148: Google Analytics figures in the public API and MCP server

**Status:** accepted (2026-12-31). Refs #515. Builds on
[0094](0094-search-console-figures-are-queried-freely.md),
[0143](0143-the-analytics-screen.md) and [0146](0146-pages-not-found.md).

## Decision

**Two questions, both read only and from what is stored**, so an agent never uses up
Google's allowance: `GET /sites/{id}/analytics` for visits split one way, and
`GET /sites/{id}/analytics/not-found` for missing pages. The MCP server has a tool for
each. They need a token made by an owner or an admin, as the screen does.

**One split at a time, as on the screen.** `only` and `value` count the visits of one row,
such as one channel, and then only pages and dates can be asked for. Anything else is
refused with the lists there are, not answered with other figures.

**The total comes with every answer**, from the landing page figures. It isn't the sum of
the rows.

**`notes` says what is missing in words**, first in what the MCP tools return: days not
held, samples, numbers held back, visits with no page named, unknown revenue, and that
visits from AI tools are a floor. An agent that only reads the rows would take unknown
for 0.

**A period is only compared when figures go back that far.** Otherwise the answer comes
without the comparison, and a note says why.

**The words that find missing pages can't be changed here.** That makes Google be asked for
every day again, which is a person's choice.

## Consequences

- A search can't be joined to a visit. The tools say so, as an agent with both would be
  tempted to.
- `/not-found` leaves out what only the screen needs, such as page ids.
