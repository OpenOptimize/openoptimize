# 0212: Alerts are one list, dealt with where they are read

**Status:** accepted (2026-12-31). Builds on [0210](0210-alerts-engine.md) and [0211](0211-alerts-from-search-console.md).

## Context

An alert is worth having when someone can see in a few seconds what happened, whether it matters and what to do. Someone with many sites needs that without opening each one.

## Decision

- **A site's alerts have their own screen, and all sites share one list.** They are the same list, with the site's name added. With one site there is only the first.
- **For owners and admins,** as Search Console is. The API refuses everyone else.
- **The menu counts open alerts that need a look or are worth watching.** Good news waits to be read and isn't counted. When the menu shows icons only, a dot stands for the number.
- **An alert opens beside the list,** with its own address, so it can be linked to from a message. It shows what changed, the figures now and before, a chart, and the pages or
  searches behind it. Each page has the same **Optimize** or **Continue** as in Pages. Each search opens in Search Console.
- **The list names the first three pages or searches,** which say more than how they were found.
- **The chart covers 91 days, and marks the days since it began** when that is known. Most checks compare weeks, so they can say only when they found it. A day whose figures aren't known is a gap, never 0.
- **How it was worked out, and what it leaves out, is behind the question mark** beside the explanation.
- **Three ways to deal with one:**
  - **Resolve:** it was dealt with. It opens again if the check still finds it after 4 weeks.
  - **Snooze:** hidden for 1, 2 or 4 weeks. Once that has passed it counts as open, whether or not new figures came in.
  - **Dismiss:** it isn't a problem. It stays quiet unless it has been over for a week and comes back.
- **One that is over by itself can't be opened again,** as the figures no longer show it.
- **When some checks can't answer, a line above the list says how many and why,** so an empty list is never read as all being well. The list for all sites names the sites it is so for. An empty list for one site says up to which day it was checked.
- **The screens know no check by name.** A check brings its own title, words, figures, chart and limits, so another area's checks show without a change here. A figure says which way
  is better, and only then is a change in it green or red: more clicks are good, more errors aren't. Every limit is a number.
- **Limits are changed for each site, and saved one check at a time.** Only what someone changed is stored, so better starting limits reach the other sites. A changed limit has
  the check answer again at once (0210).

## Consequences

- Alerts from before a check was turned off end with it, and stay under Resolved.
- The counts are read every 5 minutes and after every change, so an alert can be a few minutes old before the menu shows it.
