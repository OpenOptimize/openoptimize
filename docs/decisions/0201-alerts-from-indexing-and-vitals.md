# 0201: What alerts say about indexing and Core Web Vitals

**Status:** accepted (2026-12-31). Refs #437. Builds on [0210](0210-alerts-engine.md), [0195](0195-asking-google-about-each-page.md),
[0197](0197-pages-that-need-attention.md) and [0199](0199-core-web-vitals.md).

## Context

The Indexing screen shows which pages dropped out, but someone has to look. Both sources are about how things stand, not about figures for a day: Google is asked about each page in
turn, and Core Web Vitals come once a week for 28 days at a time.

## Decision

Five checks, each with a fixed rule. A person can change the limits in **bold** for each site, or turn a check off.

| Check | Says it when | Level |
|---|---|---|
| Pages dropped out of Google | **1** page or more was in the index, by our own checks, and no longer is | Needs a look, or Watch when none had a click in the last 28 days |
| New pages not in Google | **1** page or more still isn't indexed **14** days after it was found | The same |
| Too few pages in Google | Under **50%** of the pages Google answered for are indexed, with **20** answered for or more | Needs a look |
| Core Web Vitals got worse | The whole site passed on phones or computers and now fails, by **10%** or more | Needs a look |
| Pages got slower | The same for a page with **10** clicks or more in 28 days, or any page without Search Console figures | Watch |

- **The rules are those of the screens.** "Dropped out" and "new" mean what they do under Needs attention (0197), so an alert and the screen can't disagree.
- **The day is the last one Google was asked on,** as an answer has no day of its own. More is found through a day, so the checks answer again each time a turn or someone's own check ends. That is about four
  times a day, and once more for each check someone asks for. For Core Web Vitals the day is the last of the newest week.
- **Pages that begin in the same week share an alert** (0210).
- **An answer that says nothing leaves a page's alert as it is,** for no longer than the alert could last anyway. So does a page or site Google has no Core Web Vitals for any more.
- **The share needs an answer for 80% of the pages.** Under that the check says it can't say, as Google is asked first about pages with clicks, which are more often indexed. An open alert is over at 2 points above the limit.
- **Core Web Vitals are compared with the last week that passed,** however slowly it went since. The figure that fails has to be 10% worse, so one that crosses the limit by a hair isn't said. A move in CLS under 0.02 isn't either.
  A figure that was missing in that week can't be called worse, though an alert that is open stays while it fails. A week without enough figures says nothing either way. An open alert is over once it passes again.
- **After eight weeks it is how things are now,** for pages that dropped out and for Core Web Vitals. A new page is new for 90 days (0197). A share under the limit is said for as long as it is, as the limit is the person's own.
- **Turning checking off, or taking away the site's last Search Console property, ends its alerts,** as nothing would say any more that they are over.
- **A round of Core Web Vitals that was cut short isn't looked at.** It would say that pages it didn't get to are as they were.
- **What was before is a figure of its own** for Core Web Vitals. The alerts screens take a higher figure for a better one.

## Consequences

- A page is said to have dropped out on the day it was noticed. On a site too large to ask about in a day, that can be days later.
- Pages someone took down on purpose are said too, with Google's reason beside them. They can be dismissed.
- A site with many addresses that lead to others can sit under 50% and be fine. The alert says so, and the limit can be lowered.
- Real accounts will show whether the starting limits are right.
