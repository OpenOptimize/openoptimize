# Adding a check for alerts

A check looks at one site's data when new data comes in, and says what it finds. The engine keeps an
alert for each problem, updates it while it lasts and resolves it once it is over. Why it works
this way is in [decision 0210](../../docs/decisions/0210-alerts-engine.md).

## 1. Write it

```python
# backend/bing/checks.py
from ninja import Field, Schema

from alerts.registry import LOOK, CannotSay, Figure, Found, Look


class ClicksFell(Schema):
    percent: float = Field(default=20, gt=0, le=100, title="Fell by at least (%)")
    least: int = Field(default=20, ge=1, title="Fewest clicks lost")


def clicks_fell(look: Look) -> list[Found]:
    now, before = two_weeks(look.workspace, look.site.id, look.day)  # yours to write
    if now is None or before is None:
        raise CannotSay("Some of the days are missing.")
    lost = before - now
    # One already found is over at half the limits, so it doesn't come and go every day.
    easier = 0.5 if look.was("") else 1
    if lost < look.settings.least * easier or lost * 100 < before * look.settings.percent * easier:
        return []
    return [
        Found(
            title="Clicks from Bing fell",
            severity=LOOK,
            what="Fewer clicks in the last 14 days than in the 14 before.",
            figures=[Figure("Clicks", now, before, better="more")],
        )
    ]
```

- **Return every problem that is there now,** each time, for as long as it lasts. One you leave out is over.
- **`subject` tells problems of one check apart,** such as a page's id. The same problem must have the same
  one each time, so never put a figure or a date in it. A check that finds one thing at most leaves it empty.
- **One alert for many pages or searches.** A check that can find hundreds uses `groups.grouped`, which puts those that began in the
  same week in one alert and keeps each there until it is over. Give each `Found` its keys as `members`. See `googledata/checks.py`.
- **Say when you can't say.** Unknown is never 0. Raise `CannotSay("why")` when the days needed are missing: nothing
  is opened or resolved, and you are asked again. If that is so for one problem only, add its
  subject to `look.unsure`: its alert stays as it is, and you are asked again.
- **Ask for more before saying it is over.** `look.going` has what you found before, by subject, and `look.was(subject)`
  gives one of them. Use a gentler limit for
  those, or a problem right at its limit comes and goes every day.
- **Give a minimum size.** A small site must not get alerts about nothing.
- **Use the counting rules there are** (`googledata/figures.py` and `query.py` for Search Console). No AI and no randomness.
- `began` is the first day it shows in the data. `series` is for the chart (`series_name` says of what), oldest first, with `None` for a day nothing is known
  about. `items` are the pages or searches behind it: give a page its `page` id so it can be optimized. At most 200 are kept.
- A check that can take many minutes calls `look.alive()` between its parts, or the run is taken for one that stopped.
- **Say which way is better** when a figure has a `before`: `better="more"` for clicks, `better="less"` for errors. The screens color the
  change by it. Left out, it has no color.
- Every setting is a number with a default and a `title`. They become the check's form in the site's settings.
- Never put a figure, an address or a search in a log.

## 2. Register it

```python
# backend/bing/apps.py, in ready()
from alerts import registry

from . import checks, days

registry.source("bing", "Bing", days.whole_until)
registry.register(
    "bing.clicks-fell",
    "Clicks from Bing fell",
    checks.ClicksFell,
    checks.clicks_fell,
    source="bing",
    about="Compares the last 14 days with the 14 before.",
)
```

`whole_until(workspace, site_id)` gives the newest day whose figures are all in. It gives `None` when the site has no such
data, which ends its alerts, and raises `CannotSay` when the first is still to come. Only count what an import has finished with: each check answers once for
a day, so one that was half in would never be looked at again. Data without days
of its own, such as a daily look at which pages are indexed, uses the day it was looked at.

The name is stored, so never change it. `on=False` has it start turned off. `every_look=True` runs it every time
the source is looked at, for problems with the source itself, such as a sign-in that ended.

List your app after `alerts` in `INSTALLED_APPS`, or before it: either works.

## 3. Say when to look

```python
from alerts import runs

runs.queue(workspace, site_ids, "bing")
```

Call it in the transaction that finishes bringing the source up to date, which must hold the workspace (`hold_workspace`). When that failed or is stuck
half way, add `brought=False`, and only the checks with `every_look` run. Each check runs once for each new
day, so calling it when nothing is new is fine. There is no timer. When what a site takes from the source changes,
such as another property, call `runs.again(workspace, site_id, ["bing"])` last in that transaction, which must hold the site: they answer again
for the day they already have. When a first import finishes, `runs.queue(..., anew=True)` does the same without holding the site.

## 4. Test it

`tests/test_alerts.py` has a made-up source to copy. Test each limit from both sides, a missing day, a site too small for it, and
that it is over when it should be. Write the rule and its limits in a decision record.
