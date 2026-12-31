# 0147: What alerts say about Google Analytics figures

**Status:** accepted (2026-12-31). Refs #515. Builds on [0210](0210-alerts-engine.md)
and [0141](0141-google-analytics-figures.md).

## Context

A site's visits can fall while its search figures look fine, and tracking breaks without
anyone noticing: a new theme drops the Google tag, or a cookie banner blocks it. Visits
that weren't counted can't be added later, so that should be said within days.

## Decision

Four checks, each with a fixed rule. A person can change the limits in **bold** for each
site, or turn a check off.

| Check | Says it when |
|---|---|
| Visits fell | The last 7 days are **25%** and **30** visits below a usual week, and lower than each of the four before |
| Key events fell | The same, with **30%** and **10** key events |
| Google Analytics stopped counting | Two days or more in a row have at most a twentieth of the usual visits, where **20** or more were usual |
| Figures stopped coming in | The Google sign-in ended or the keys were refused: at once. An import that fails for another reason: after **48** hours without a finished one |

- **Only finished days count.** The two newest are left out, as on the screen (0143). With
  several properties, a day counts once all of them have it.
- **A usual week is the middle one of the four before.** A fall must also be more than
  chance: three times the square root of what was expected.
- **A dip that comes every year is left out**, when there are figures for last year.
- **Counting is compared with the same weekdays**, and with the quietest of the last
  four. A site nobody visits on weekends hasn't stopped then. It works again once a day
  has a quarter of its usual visits.
- **When counting stopped, the falls aren't said too.** They have the same cause.
- **An open fall is over at half its limits**, and after 8 weeks it is how things are now.
- **A missing day is never a fall.** The check says it can't say, and is asked again.
- **A fall names what fell most**: the channels, and the pages or key events behind it. It
  never says why.

## Consequences

- A tag that broke is said about four days later, as Google needs up to two to count a
  day. An alert sooner would be wrong whenever Google is late.
- Google can move key events between visits for up to 12 days. That changes which channel
  has them more than how many there are, so the check doesn't wait for it.
- These use the same shape of rule as the Search Console checks, written on their own so
  that neither has to wait for the other. They can share one place later.
- Real sites will show whether the starting limits are right.
