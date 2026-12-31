# 0210: Alerts are kept for as long as a problem lasts, and checks register themselves

**Status:** accepted (2026-12-31). Builds on [0005](0005-background-jobs-in-postgres.md), [0040](0040-export-and-delete-a-workspace.md),
[0082](0082-work-that-comes-round-again.md) and [0117](0117-search-console-answers-are-never-quietly-wrong.md).

## Context

A site's figures come in by themselves, and someone still has to open the app to see that something changed. Several kinds of data will
want to say so: Search Console first, then Bing, Analytics, crawlers and indexing. If each built its own, people would get several lists, several sets of
settings and several emails about one thing.

## Decision

- **One app, `alerts`, knows no kind of data.** It has a registry of sources and checks (`registry.py`). Another app adds its own in
  a few lines. [The how-to](../../backend/alerts/README.md) shows them.
- **A check runs when its source has been looked at, never on a clock alone.** Whatever brings the data in queues a job at the end. A check answers
  once for each new day of data. When several days come in together, it is asked about the newest only: yesterday's news of a problem that is over is noise.
- **A few checks run at every look,** new day or not. Those are about the source itself, such as a sign-in that ended, when no new day ever comes. A failed import
  runs these alone, and so does the regular look that finds an import still under way: the newest day may only be half in.
- **A check gives back everything that is wrong now.** The engine works out what is new, what goes on and what is over. A check never sees or writes an
  alert, so no two of them can do it differently.
- **An alert is one problem for as long as it lasts.** It has a subject that tells it from the check's others, and the database allows one that isn't over for
  each. Finding it again updates its text, figures and list. The day it began stays as first found.
- **What the check says and what people say are kept apart.** `over` is the check's. `status` (open, resolved, dismissed, snoozed) is what people see.
  - When it is over, an open or snoozed alert resolves by itself.
  - **Back within 7 days, it is the same alert,** opened again and counted. A problem at its limit then can't make a new one every other day.
  - **Dismissed means don't tell me about this one.** It stays so while the problem lasts, and if it is back within those 7 days. After that it is a new problem.
  - **Resolved by a person is taken at its word for 28 days** while the check still finds it, as what they did can take weeks to show. After that it opens again.
    If the check says it is over and then it comes back, it opens at once.
  - **Snoozed opens again at the first new data after its date,** if the problem is still there.
- **What begins together is one alert.** A check that can find hundreds of pages or searches puts those it first finds within 7 days in one alert.
  Each stays there until it is over, and goes back to it if it returns within 7 days. So such a check opens one new alert a week at most, and dismissing one says nothing of pages that come later.
- **Unknown is not over.** A check with days missing says it can't say. Then nothing opens and nothing resolves, the reason is kept, and it is asked again at
  the next look. It can say so for one subject alone, and is asked again then too. The same goes for a source whose first import hasn't finished.
- **A check that breaks stops nothing else.** The log has the check, the site and the kind of error, never its message, which could hold a site's figures.
- **Settings are the check's own class,** by site. Only what someone changed is stored, so a better starting limit reaches everyone else. A change has the
  check answer again from the data already here. Turning it off resolves its alerts.
- **A day of Search Console counts once every property of the site has its pages and searches.** Otherwise a site with two would seem to fall each time one
  came in before the other. One more than 10 days behind the rest has stopped, and doesn't hold them back. Nor does one with figures on fewer than 20 of its
  last 28 days: Google lists no day it had nothing on, so there may be nothing to wait for.
- **When what a site covers or its properties change, its checks answer anew,** and again when a new property's first import finishes. An answer being worked
  out meanwhile is thrown away. With no property left, their alerts are over.
- **Alerts are for owners and admins,** as the figures in them are.
- **Locks:** workspace → job → site → the check's row → its alerts, in id order. They come after briefs and publishing and before webhooks. A run reads outside any
  transaction, then writes one check at a time, and throws its answer away if the check's settings or day changed meanwhile.
- **They have a worker thread of their own** (`WORKER_ALERT_THREADS`), so neither a brief nor the next import waits.
- **Alerts and settings are in the workspace's export** and go when the site or the workspace does.

## Consequences

- An alert can be no newer than the data. Google's final figures are two or three days old.
- With imports turned off, nothing is looked at and nothing is said.
- An alert keeps at most 200 pages or searches and says how many there were. Its chart keeps 500 days.
- A first import has to finish before anything is looked at, which can take hours.
