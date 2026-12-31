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
    if lost < look.settings.least or lost * 100 < before * look.settings.percent:
        return []
    return [
        Found(
            title="Clicks from Bing fell",
            severity=LOOK,
            what="Clicks fell by more than usual, compared with the same days a week before.",
            figures=[Figure("Clicks", now, before)],
        )
    ]
```

- **Return every problem that is there now,** each time, for as long as it lasts. One you leave out is over.
- **`subject` tells problems of one check apart,** such as a page's id. The same problem must have the same
  one each time, so never put a figure or a date in it. A check that finds one thing at most leaves it empty.
- **Say when you can't say.** Unknown is never 0. Raise `CannotSay("why")` when the days needed are missing: nothing
  is opened or resolved, and you are asked again. If that is so for one problem only, add its
  subject to `look.unsure`.
- **Ask for more before saying it is over.** `look.open` has the subjects you found before. Use a gentler limit for
  those, or a problem right at its limit comes and goes every day.
- **Give a minimum size.** A small site must not get alerts about nothing.
- **Use the counting rules there are** (`googledata/figures.py` and `query.py` for Search Console). No AI and no randomness.
- `began` is the first day it shows in the data. `series` is for the chart, oldest first, with `None` for a day nothing is known
  about. `items` are the pages or searches behind it: give a page its `page` id so it can be optimized. At most 200 are kept.
- Every setting needs a default and a `title`. They become the check's form in the site's settings.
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

`whole_until(workspace, site_id)` gives the newest day whose figures are all in, or `None` with none. Data without days
of its own, such as a daily look at which pages are indexed, uses the day it was looked at.

The name is stored, so never change it. `on=False` has it start turned off. `every_look=True` runs it every time
the source is looked at, for problems with the source itself, such as a sign-in that ended.

List your app after `alerts` in `INSTALLED_APPS`, or before it: either works.

## 3. Say when to look

```python
from alerts import runs

runs.queue(workspace, site_ids, "bing")
```

Call it in the transaction that finishes bringing the source up to date, and when that failed. Each check runs once for each new
day, so calling it when nothing is new is fine. There is no timer. When what a site takes from the source changes,
such as another property, add `anew=True` and they answer again for the day they already have.

## 4. Test it

`tests/test_alerts.py` has a made-up source to copy. Test each limit from both sides, a missing day, a site too small for it, and
that it is over when it should be. Write the rule and its limits in a decision record.
