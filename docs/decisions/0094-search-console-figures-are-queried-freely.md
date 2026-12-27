# 0094: Search Console figures are queried freely, and every answer says what it leaves out

**Status:** accepted (2026-12-28). Refs #430. Builds on
[0071](0071-search-console-figures.md), [0081](0081-everything-search-console-has.md) and
[0093](0093-every-split-search-console-gives.md).

## Context

Everything Search Console gives is imported, and none of it could be reached from outside the app.
People want to ask an AI agent about it. An agent asks things nobody planned a report for, and it
believes what it is given: a split that leaves out rare searches, or a day not in yet, would be
passed on as a total.

## Decision

- **One question, not a report for each need.** `POST /api/v1/sites/{id}/search-console/query` takes
  what to split by, filters, limits on figures, a sort and a period to compare with. It is a `POST`
  because a question can be long. It changes nothing.
- **It only reads what is stored.** It never calls Google, so it costs nothing and can go back
  further than Google does.
- **The coarsest split that can answer is used**, as Google gives the most of those.
- **`figures.py` still decides what counts for a site**, as for every screen (0081): the property's
  own figures when one covers exactly what the site does and has every day, or else by page. Both
  periods of a comparison are counted the same way.
- **Every answer says what it leaves out**: how it was counted, whether rows can fall short of the
  total (`partial`), the total itself (`whole`), days missing or cut short, and `notes` in words. The
  MCP tools put the notes before the figures.
- **A property without the days is named.** One added later than a site's others, or that has stopped
  coming in, would otherwise look like pages that gained or lost everything. Google lists only days
  with figures, so one that was imported once a day was final and has none was only quiet. Within
  five days it can't be told, and the note says that instead.
- **Unknown is never 0.** Days when Google didn't tell branded searches apart are said to be missing.
- **Search appearances are never added up**, as one result can have several.
- **Days not final are only given when asked for** with `newest`, and never beside final ones.
- **A question with no answer is refused**, with the splits there are. It is never answered by
  something near it.
- **One property can be asked for whole**, for figures Google has only by property when none covers
  exactly what the site does.
- **It stops after 25 seconds**, for all the statements an answer takes, and says how to ask for
  less. An answer has up to 5,000 rows, and the next ones are asked for with `offset`.
- **Only an owner's or admin's token can read figures**, as in the app.
- **The MCP server has no logic of its own.** Its two ready-made tools, for pages losing clicks and
  for searches close to the top, are fixed questions to the same address.

## Consequences

- A new split needs a kind in `kinds.py` and a place in the order in `query.py`.
- Hours and branded searches can't be combined with everything. The refusal lists what can.
- `whole` costs a second query for each question with a split.
