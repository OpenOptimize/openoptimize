# 0213: Your own alerts are tried on the last 90 days first

**Status:** accepted (2026-12-31). Builds on [0210](0210-alerts-engine.md) and [0212](0212-alerts-screens.md).

## Context

The checks that come with the app can't know that one part of a site matters more, or that a site must not fall below a number. People can say so, but few can guess
whether a rule will tell them once a year or every day.

## Decision

- **A rule is a figure, a period, and a change or a limit,** with any number of filters that all have to hold. The figure is clicks, impressions, CTR or average position. The
  period is 1, 7, 14, 28 or 91 days. Filters are on page, search, country and device.
- **A change is from the days just before, or the same days a year before.** One day is compared with the same day a week before, or every weekend would be a fall. A year is 364 days, so weekdays match.
- **A position gets worse or better, by places.** A percentage of a position means nothing.
- **The form shows what the rule would have done in the last 90 days** before it is saved: how many alerts, when, and the figure for each day. The preview and the
  real check are the same code, and a test runs both day by day and compares them.
- **One that comes back within 7 days is the same alert,** in the preview as in the engine (0210).
- **Exactly what was asked for.** The built-in checks have limits against chance, and ease off once an alert is open. These don't, as someone chose the limit. The preview and **Fewest impressions**, which
  counts the larger of the two periods, are how to keep them quiet.
- **Unknown is never 0.** A period with a day that never came in is not judged: nothing opens and nothing ends. The form says how many days that is so for. A period without impressions has no
  CTR or position, which meets no rule: to hear of a search that is gone, watch its impressions. A rise from nothing has no percentage, so it meets a rule in
  numbers only.
- **They are one check with many rules,** registered like any other. So they run once for each new day of data, end by themselves, and are listed, counted and dealt with like the rest. One that can't answer doesn't stop the others.
- **Changing the rule starts a new alert.** The old one ends at once, as does that of a rule turned off or deleted. What someone dismissed was the old rule. A new name or level changes the alert there is.
- **An alert lists up to 10 pages:** those that moved the most that way, or for CTR, positions and limits those shown the most.

## Consequences

- A preview adds up as much as the check does, so it has the same 25 seconds as any question about figures. A site with very many rows and a filter on part of a search can run out, and says so. The check itself
  gets 4 minutes for each rule.
- With a filter on searches the figures leave out rare searches, as Google does. The form says so.
- There are no limits on how many a site has. Each adds a little time to the check for a new day.
