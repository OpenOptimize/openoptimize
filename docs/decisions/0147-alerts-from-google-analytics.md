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
| Google Analytics stopped counting | Two days or more in a row have at most a twentieth of the usual visits, where **20** or more were usual. Weekdays that usually have fewer than 4 say nothing and are passed over |
| Figures stopped coming in | The Google sign-in ended or the keys were refused: at once. An import that fails for another reason: after **48** hours without a finished one. One of several properties is more than 10 days behind the rest: at once |

- **Only finished days count.** The two newest are left out, as on the screen (0143), and so is
  a day last read while it was one of them. An import that takes days reads it again.
- **With several properties, a day counts once all of them have it.** Without one, the site's
  visits would look like a fall. So one that no longer comes in holds the other checks up,
  and that is said.
- **A usual week is the middle one of the four before.** A fall must also be more than
  chance: three times the square root of what was expected.
- **A dip that comes every year is left out**, when there are figures for last year. A week
  counting had stopped in last year says nothing about that, so the fall is said. A site that
  all but closes each year at the same time is then told so each year: better than silence
  about a fall that is real.
- **Counting is compared with the same weekdays**, and with the quietest of the last
  four. A site nobody visits on weekends hasn't stopped then. It works again once a day
  has a quarter of its usual visits.
- **When counting stopped on any of the last 7 days, no fall is said.** It has the same cause.
  With that check turned off, or its limit too high for the site, the fall is said.
- **Every stop is worked out from the figures alone**, day by day, so the days of one are never
  part of what is usual after it, for visits or key events. So a tag that comes back with less
  is a fall. After 8 weeks it is how things are now.
- **An open fall is over at half its limits**, and after 8 weeks it is how things are now.
- **A missing day is never a fall.** The check says it can't say, and is asked again.
- **A fall names what fell most**: the channels, and the pages or key events behind it. It
  never says why. They are compared with the newest whole week before it that had counting
  in it, as the days of a stop would name the wrong ones.

## Consequences

- A tag that broke is said about four days later, as Google needs up to two to count a
  day. An alert sooner would be wrong whenever Google is late.
- Google can move key events between visits for up to 12 days. That changes which channel
  has them more than how many there are, so the check doesn't wait for it.
- These use the same shape of rule as the Search Console checks, written on their own so
  that neither has to wait for the other. They can share one place later.
- Real sites will show whether the starting limits are right.
