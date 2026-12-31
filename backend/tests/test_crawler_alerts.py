"""What alerts say about crawlers: docs/decisions/0192. Every log here is made up."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from alerts import registry, runs
from alerts.models import Alert, SiteCheck
from briefs import jobs
from briefs.models import Job
from crawlers import alerting
from crawlers.models import CrawlerLog, LogBatch
from sites.models import Site

from .helpers import send
from .test_crawler_logs import add_file, count, site  # noqa: F401 - fixtures
from .test_crawler_reading import GPTBOT, asked, text
from .test_crawlers_screen import BINGBOT, FAKE, TODAY, ago, checked  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db(transaction=True)
DAY = timedelta(days=1)


def work() -> None:
    while jobs.run_next(jobs.ALERT_KINDS):
        pass
    assert not Job.objects.filter(kind=runs.JOB_KIND, status=Job.Status.FAILED).exists()


def bring(client, at: dict, *lines: str, name: str = "a.log") -> None:
    """A file is added and counted, and the checks that follow are run."""
    add_file(client, at, text(*lines), name=name)
    count()
    work()


def steady(first: int, last: int, agent: str | None = None, path: str = "/au/a", **more) -> list[str]:
    """One request a day, from so many days ago to so many."""
    agents = {} if agent is None else {"agent": agent}
    return [asked(path, at=ago(day), **agents, **more) for day in range(first, last - 1, -1)]


def look(at: dict, back: int = 1, going: dict | None = None, **limits) -> registry.Look:
    row = Site.objects.get(id=at["id"])
    kinds = {"stopped": alerting.Stopped, "errors": alerting.Errors, "blocked": alerting.Blocked}
    settings = kinds[limits.pop("of")](**limits)
    return registry.Look(row.workspace, row, TODAY - DAY * back, settings, going or {})


def names(found) -> list[str]:
    return [f.subject for f in found]


def going(began, status="open") -> registry.Going:
    return registry.Going(Alert.Status(status), began, began, [], {}, [])


# --- a crawler that stopped -------------------------------------------------------------------


def test_a_crawler_that_came_daily_and_then_not_has_stopped(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 0), *steady(40, 6, BINGBOT))
    alert = Alert.objects.get()
    assert (alert.check_name, alert.subject, alert.severity) == ("crawlers.stopped", "bingbot", "look")
    assert alert.title == "Bingbot stopped coming" and alert.began == TODAY - 5 * DAY
    assert "came on 28 of 28 days" in alert.what and "5 since" in alert.what
    assert alert.series["points"][-1]["value"] == 0 and alert.series["points"][-6]["value"] == 1


def test_it_waits_for_enough_days(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 1), *steady(40, 5, BINGBOT))
    assert alerting.stopped(look(site, of="stopped")) == []
    assert names(alerting.stopped(look(site, of="stopped", days=4))) == ["bingbot"]


def test_days_with_no_log_dont_count_as_days_without_it(owner, site):  # noqa: F811
    # Nothing at all came in for 3 of the days since.
    lines = [line for day in (*range(40, 5, -1), 1, 2) for line in steady(day, day)]
    bring(owner, site, *lines, *steady(40, 6, BINGBOT))
    assert alerting.stopped(look(site, of="stopped")) == []


def test_one_that_came_now_and_then_or_hardly_at_all_hasnt_stopped(owner, site):  # noqa: F811
    seldom = [asked("/au/a", BINGBOT, ago(day, m)) for day in range(40, 5, -3) for m in range(5)]
    bring(owner, site, *steady(40, 1), *seldom, *steady(24, 6, GPTBOT))
    assert alerting.stopped(look(site, of="stopped")) == []
    assert names(alerting.stopped(look(site, of="stopped", least=19))) == ["gptbot"]


def test_it_is_over_when_it_comes_back(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 0), *steady(40, 6, BINGBOT))
    bring(owner, site, *steady(1, 1, BINGBOT), name="b.log")
    alert = Alert.objects.get()
    assert alert.over is not None and alert.status == "resolved"


def test_a_log_whose_checks_nearly_all_fail_says_nothing(owner, site):  # noqa: F811
    fakes = [asked("/au/a", at=ago(day, m), ip=FAKE) for day in range(7, 0, -1) for m in range(5)]
    bring(owner, site, *steady(40, 8), *fakes, *steady(0, 0))
    assert not Alert.objects.exists()
    assert "fails its check" in SiteCheck.objects.get(check_name="crawlers.stopped").unsure


# --- errors -----------------------------------------------------------------------------------


def errors(first: int, last: int, each: int, status=500, path="/au/x") -> list[str]:
    days = range(first, last - 1, -1)
    return [asked(path, at=ago(day, 10 + m), status=status) for day in days for m in range(each)]


def test_more_server_errors_than_the_week_before(owner, site):  # noqa: F811
    fine = [asked("/au/a", at=ago(day, 30 + m)) for day in range(14, 0, -1) for m in range(5)]
    bring(owner, site, *fine, *steady(0, 0), *errors(14, 8, 1), *errors(7, 1, 5))
    found = alerting.errors(look(site, of="errors"))
    assert names(found) == ["server"]
    assert (found[0].figures[0].now, found[0].figures[0].before) == (35, 7)
    assert [(i.name, i.figures[0].now) for i in found[0].items] == [("https://example.com/au/x", 35)]
    assert Alert.objects.filter(check_name="crawlers.errors", subject="server").count() == 1


def test_more_crawling_isnt_more_errors(owner, site):  # noqa: F811
    busy = [asked("/au/a", at=ago(day, 30 + m)) for day in range(7, 0, -1) for m in range(20)]
    before = [asked("/au/a", at=ago(day, 30 + m)) for day in range(14, 7, -1) for m in range(4)]
    bring(owner, site, *before, *errors(14, 8, 1), *busy, *errors(7, 1, 5))
    assert alerting.errors(look(site, of="errors")) == []


def test_a_few_more_errors_are_nothing(owner, site):  # noqa: F811
    bring(owner, site, *steady(20, 1), *errors(5, 2, 5)[:19])
    assert alerting.errors(look(site, of="errors")) == []
    assert names(alerting.errors(look(site, of="errors", least=19))) == ["server"]


def test_pages_that_went_missing_count_and_made_up_addresses_dont(owner, site):  # noqa: F811
    never = errors(7, 1, 9, status=404, path="/au/never")
    gone = [*steady(20, 8, path="/au/x"), *errors(7, 1, 4, status=404)]
    bring(owner, site, *steady(20, 1), *never)
    assert alerting.errors(look(site, of="errors")) == []
    bring(owner, site, *gone, name="b.log")
    found = alerting.errors(look(site, of="errors"))
    assert names(found) == ["missing"] and found[0].figures[0].now == 28


def test_errors_stay_beside_the_week_before_they_rose(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 1), *errors(15, 1, 5))
    was = {"server": going(TODAY - 15 * DAY)}
    assert alerting.errors(look(site, of="errors")) == []
    assert names(alerting.errors(look(site, of="errors", going=was))) == ["server"]
    assert alerting.errors(look(site, of="errors", going={"server": going(TODAY - 40 * DAY)})) == []


def test_errors_cant_be_told_with_days_missing(owner, site):  # noqa: F811
    bring(owner, site, *steady(20, 5), *steady(1, 1))
    with pytest.raises(registry.CannotSay):
        alerting.errors(look(site, of="errors"))


# --- turned away -----------------------------------------------------------------------------


def turned(times: int, given: int, status=403) -> list[str]:
    agent = {"agent": GPTBOT}
    no = [asked("/au/a", at=ago(1 + n % 5, n), status=status, **agent) for n in range(times)]
    return no + [asked("/au/b", at=ago(1 + n % 5, 100 + n), **agent) for n in range(given)]


def test_an_ai_crawler_mostly_refused_is_turned_away(owner, site):  # noqa: F811
    bring(owner, site, *steady(20, 0), *turned(10, 10))
    alert = Alert.objects.get(check_name="crawlers.ai-blocked")
    assert (alert.subject, alert.title) == ("gptbot", "GPTBot is being turned away")
    assert "10 of its 20 requests" in alert.what and "with 403" in alert.what
    assert alert.began == TODAY - 5 * DAY


@pytest.mark.parametrize(("no", "yes", "status"), [(9, 0, 403), (10, 11, 403), (30, 0, 404)])
def test_one_mostly_let_in_or_that_found_nothing_isnt(owner, site, no, yes, status):  # noqa: F811
    bring(owner, site, *steady(20, 1), *turned(no, yes, status))
    assert alerting.blocked(look(site, of="blocked")) == []


def test_a_search_engine_refused_isnt_an_ai_crawler(owner, site):  # noqa: F811
    bring(owner, site, *steady(20, 1, status=403), *errors(7, 1, 5, status=403))
    assert alerting.blocked(look(site, of="blocked")) == []


def test_one_that_hardly_came_since_may_still_be_turned_away(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 1), *steady(9, 9, GPTBOT, status=403))
    asked_of = look(site, of="blocked", going={"gptbot": going(TODAY - 12 * DAY)})
    assert alerting.blocked(asked_of) == [] and asked_of.unsure == {"gptbot"}
    later = look(site, of="blocked", going={"claudebot": going(TODAY - 12 * DAY)})
    assert alerting.blocked(later) == [] and later.unsure == set()


# --- the log itself, and when they run ---------------------------------------------------------


def sent(site: dict, **ago_) -> None:  # noqa: F811
    at = timezone.now() - timedelta(**ago_)
    rows = CrawlerLog.objects.filter(site_id=site["id"])
    rows.update(received_at=at, kept_at=at, looked=None)


def daily(monkeypatch) -> None:
    monkeypatch.setattr(alerting, "FROM_HOUR", 0)
    alerting.look_daily()
    work()


def test_a_log_that_stops_is_told_and_is_over_when_it_starts_again(owner, site, monkeypatch):  # noqa: F811
    send(owner, "post", f"/api/sites/{site['id']}/crawler-log")
    bring(owner, site, *steady(20, 4))
    sent(site, days=4)
    daily(monkeypatch)
    alert = Alert.objects.get()
    assert (alert.check_name, alert.began) == ("crawlers.silent", TODAY - 3 * DAY)
    assert "Nothing has been sent since" in alert.what
    bring(owner, site, *steady(3, 0), name="b.log")
    assert Alert.objects.get().over is not None


def test_a_log_is_not_silent_too_soon_nor_when_files_are_added_by_hand(owner, site, monkeypatch):  # noqa: F811
    bring(owner, site, *steady(20, 4))
    sent(site, days=4)
    daily(monkeypatch)
    assert not Alert.objects.exists()
    send(owner, "post", f"/api/sites/{site['id']}/crawler-log")
    bring(owner, site, *steady(3, 3), name="b.log")
    sent(site, days=3)
    daily(monkeypatch)
    assert not Alert.objects.exists()


def test_each_site_is_looked_at_once_a_day(owner, site, monkeypatch):  # noqa: F811
    bring(owner, site, *steady(20, 1))
    CrawlerLog.objects.update(looked=None)
    before = Job.objects.filter(kind=runs.JOB_KIND).count()
    daily(monkeypatch)
    daily(monkeypatch)
    assert Job.objects.filter(kind=runs.JOB_KIND).count() == before + 1
    CrawlerLog.objects.update(looked=TODAY - DAY)
    monkeypatch.setattr(alerting, "FROM_HOUR", 24)
    alerting.look_daily()
    assert Job.objects.filter(kind=runs.JOB_KIND).count() == before + 1


def test_the_newest_day_is_one_that_is_over(owner, site):  # noqa: F811
    row = Site.objects.get(id=site["id"])
    assert alerting.newest(row.workspace, row.id) is None
    bring(owner, site, *steady(5, 3))
    assert alerting.newest(row.workspace, row.id) == TODAY - 4 * DAY
    bring(owner, site, *steady(2, 0), name="b.log")
    assert alerting.newest(row.workspace, row.id) == TODAY - DAY


def test_a_silent_log_waits_for_what_is_still_to_be_counted(owner, site, monkeypatch):  # noqa: F811
    send(owner, "post", f"/api/sites/{site['id']}/crawler-log")
    bring(owner, site, *steady(20, 4))
    sent(site, days=4)
    log = CrawlerLog.objects.get()
    LogBatch.objects.create(
        workspace_id=log.workspace_id, log=log, rows=[], received=timezone.now(), due=timezone.now() + DAY
    )
    daily(monkeypatch)
    assert not Alert.objects.exists()
