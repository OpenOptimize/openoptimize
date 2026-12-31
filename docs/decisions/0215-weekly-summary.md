# 0215: A weekly summary goes to the same places as alerts

**Status:** accepted (2026-12-31). Builds on [0214](0214-where-alerts-go.md) and [0211](0211-alerts-from-search-console.md).

## Decision

- **It is a choice on each place alerts go,** beside its alerts or alone. So a person, Slack channel or webhook is set up, tested and turned off once. It covers what the place covers: one site or all.
- **It comes weekly, on a day and hour of the person's own clock.** With weekly alerts too, that is the same time, in two messages: one is news, the other sums up.
- **The week is the seven days to the newest final day,** beside the seven before. They have the same weekdays. The dates are in the message, as Google's figures come in two or three days late. When
  nothing has come in for a week it says so, and no old week is shown as this one.
- **A week with a day missing has no total and isn't compared.** Nor are pages or searches then.
- **What rose and fell** are pages and searches whose clicks moved by more than chance, by the same rule as the checks: at least 3 times the square root of the larger week. Most moved first, five of each for one site and
  three for each of several, with a link to them all.
- **Open alerts** are all of the site's, whatever levels the place gets. They are counted, and the most serious named.
- **What was sent to the website** is told from the app's own history of sends in the last seven days: published, updated or scheduled. For a scheduled post whose time has come, it says it was due. Only
  the website knows whether it went live, and it isn't asked. So a post that was linked or scheduled before is "published or updated".
- **A site with no figures, alerts or posts is left out,** and with nothing at all no message goes. Up to 40 sites are written out, and the rest counted. Slack gets as many as fit in one message.
- **It goes only to the place as it still is.** Working it out can take minutes, so that is asked again just before it is sent.
- **It is worked out by the worker's thread for alerts,** so no brief or import waits for it. One that didn't go is tried again as in 0214. After the last try it is dropped, as the next is a week away.
- **A webhook gets `summary.ready`** with the same numbers.

## Consequences

- Posts made or changed on the website by hand aren't in it.
- A big account's summary reads two weeks of every site's figures, so it can take some minutes.
