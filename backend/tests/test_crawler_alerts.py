"""What alerts say about crawlers: docs/decisions/0192. Every log here is made up."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.utils import timezone

from alerts import registry, runs
from alerts.models import Alert, SiteCheck
from briefs import jobs
from briefs.models import Job
from crawlers import alerting, counting
from crawlers.models import CrawlerLog, LogBatch, LogDay
from sites.models import Site

from .helpers import send
from .test_crawler_logs import add_file, count, post, site  # noqa: F401 - fixtures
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
    assert "on 28 of 28 days" in alert.what and "5 since" in alert.what
    assert alert.series["points"][-1]["value"] == 0 and alert.series["points"][-6]["value"] == 1


def test_it_waits_for_enough_days(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 1), *steady(40, 5, BINGBOT))
    assert alerting.stopped(look(site, of="stopped")) == []
    assert names(alerting.stopped(look(site, of="stopped", days=4))) == ["bingbot"]


def test_one_long_gap_doesnt_hide_the_next(owner, site):  # noqa: F811
    came = [
        asked("/au/a", BINGBOT, ago(day, m))
        for day in (*range(45, 30, -1), *range(20, 15, -1))
        for m in range(3)
    ]
    bring(owner, site, *steady(45, 0), *came)
    assert names(alerting.stopped(look(site, of="stopped"))) == ["bingbot"]
    assert alerting.stopped(look(site, of="stopped", back=3)) == []


def test_an_old_log_says_nothing_of_now(owner, site):  # noqa: F811
    bring(owner, site, *steady(60, 20), *steady(60, 30, BINGBOT))
    assert not Alert.objects.exists()
    assert "too long ago" in SiteCheck.objects.get(check_name="crawlers.stopped").unsure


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


def test_one_that_is_back_today_hasnt_stopped(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 0), *steady(40, 7, BINGBOT), *steady(0, 0, BINGBOT))
    assert not Alert.objects.exists()


def test_one_that_skips_days_is_given_longer(owner, site):  # noqa: F811
    # Away for 3 days in every 7, and last here 11 days ago.
    days = [day for day in range(40, 10, -1) if day % 7 not in (1, 2, 3)]
    came = [asked("/au/a", BINGBOT, ago(day, m)) for day in days for m in range(2)]
    bring(owner, site, *steady(40, 0), *came)
    assert alerting.stopped(look(site, of="stopped", back=5)) == []
    assert names(alerting.stopped(look(site, of="stopped", back=4))) == ["bingbot"]


def test_one_whose_checks_began_to_fail_may_still_come(owner, site):  # noqa: F811
    fakes = [line for line in steady(6, 1, BINGBOT, ip=FAKE)]
    bring(owner, site, *steady(40, 0), *steady(40, 7, BINGBOT), *fakes)
    assert not Alert.objects.exists()
    asked_of = look(site, of="stopped", going={"bingbot": going(TODAY - 6 * DAY)})
    assert alerting.stopped(asked_of) == [] and asked_of.unsure == {"bingbot"}


def test_someone_always_posing_as_it_doesnt_hide_that_it_stopped(owner, site):  # noqa: F811
    fakes = [asked("/au/a", BINGBOT, ago(day, 50), ip=FAKE) for day in range(40, 0, -1)]
    bring(owner, site, *steady(40, 0), *steady(40, 7, BINGBOT), *fakes)
    assert names(alerting.stopped(look(site, of="stopped"))) == ["bingbot"]


def test_one_that_still_reads_robots_txt_asked_for_no_page(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 0), *steady(40, 7, GPTBOT), *steady(6, 1, GPTBOT, path="/robots.txt"))
    alert = Alert.objects.get()
    assert "none of the 6" in alert.what and "still reads your robots.txt" in alert.notes[0]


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
    fine = [asked("/au/a", at=ago(day, 30 + m)) for day in range(21, 0, -1) for m in range(5)]
    bring(owner, site, *fine, *steady(0, 0), *errors(21, 8, 1), *errors(7, 1, 5))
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
    found = alerting.errors(look(site, of="errors"))
    assert names(found) == ["server"] and found[0].began == TODAY - 15 * DAY


def test_after_28_days_that_is_how_things_are(owner, site):  # noqa: F811
    bring(owner, site, *steady(60, 1), *errors(40, 1, 5))
    assert alerting.errors(look(site, of="errors")) == []
    assert names(alerting.errors(look(site, of="errors", back=15))) == ["server"]


def test_a_second_rise_is_told_whatever_is_kept_of_the_first(owner, site):  # noqa: F811
    bring(owner, site, *steady(70, 1), *errors(50, 15, 5), *errors(14, 1, 30))
    was = {"server": going(TODAY - 50 * DAY)}
    for back in (5, 4, 3, 2, 1):
        found = alerting.errors(look(site, of="errors", back=back, going=was))
        assert names(found) == ["server"] and found[0].began == TODAY - 14 * DAY


def test_a_rise_on_top_of_a_rise_starts_again(owner, site):  # noqa: F811
    bring(owner, site, *steady(70, 1), *steady(70, 1, path="/au/b"), *errors(40, 1, 5), *errors(20, 1, 60))
    for back in (14, 10, 1):
        found = alerting.errors(look(site, of="errors", back=back))
        assert names(found) == ["server"] and found[0].began == TODAY - 20 * DAY


def test_a_spike_on_top_of_a_rise_doesnt_end_it(owner, site):  # noqa: F811
    bring(owner, site, *steady(70, 1), *steady(70, 1, path="/au/b"), *errors(27, 1, 5), *errors(14, 14, 90))
    spike = alerting.errors(look(site, of="errors", back=12))
    assert names(spike) == ["server"] and spike[0].began == TODAY - 14 * DAY
    after = alerting.errors(look(site, of="errors", back=1))
    assert names(after) == ["server"] and after[0].began == TODAY - 27 * DAY


def test_addresses_past_the_most_kept_apart_arent_pages_that_worked(owner, site, monkeypatch):  # noqa: F811
    bring(owner, site, *steady(20, 1))
    monkeypatch.setattr(counting, "ADDRESSES_MAX", 1)
    more = [*errors(20, 1, 1, status=200, path="/au/new"), *errors(7, 1, 9, status=404, path="/au/made-up")]
    bring(owner, site, *more, name="b.log")
    assert alerting.errors(look(site, of="errors")) == []


def test_it_began_on_the_day_it_rose(owner, site):  # noqa: F811
    bring(owner, site, *steady(30, 1), *errors(1, 1, 30))
    assert alerting.errors(look(site, of="errors"))[0].began == TODAY - DAY


def test_a_site_already_failing_can_get_worse(owner, site):  # noqa: F811
    fine = [asked("/au/a", at=ago(day, 30 + m)) for day in range(14, 7, -1) for m in range(4)]
    bring(owner, site, *fine, *errors(14, 8, 6), *errors(7, 1, 10), *steady(0, 0))
    assert names(alerting.errors(look(site, of="errors"))) == ["server"]


def test_nothing_to_put_errors_beside_is_said(owner, site):  # noqa: F811
    bring(owner, site, *steady(7, 1), *errors(7, 1, 5))
    asked_of = look(site, of="errors")
    assert alerting.errors(asked_of) == [] and asked_of.unsure == {"server"}


def test_an_address_that_was_only_ever_sent_on_didnt_work_before(owner, site):  # noqa: F811
    moved = errors(20, 1, 1, status=301, path="/au/made-up")
    bring(owner, site, *steady(20, 1), *moved, *errors(7, 1, 9, status=404, path="/au/made-up"))
    assert alerting.errors(look(site, of="errors")) == []


def test_how_many_pages_there_were_is_kept(owner, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(alerting, "ITEMS", 2)
    each = [line for n in range(5) for line in errors(5, 1, 1, path=f"/au/x{n}")]
    bring(owner, site, *steady(20, 0), *each)
    assert Alert.objects.get(check_name="crawlers.errors").items_total == 5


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


def test_it_began_when_it_was_first_refused(owner, site):  # noqa: F811
    refused = [asked("/au/a", GPTBOT, ago(day, m), status=403) for day in range(40, 0, -2) for m in range(4)]
    bring(owner, site, *steady(60, 0), *steady(60, 41, GPTBOT), *refused)
    assert Alert.objects.get(check_name="crawlers.ai-blocked").began == TODAY - 40 * DAY


def test_a_search_engine_refused_isnt_an_ai_crawler(owner, site):  # noqa: F811
    bring(owner, site, *steady(20, 1, status=403), *errors(7, 1, 5, status=403))
    assert alerting.blocked(look(site, of="blocked")) == []


def test_one_that_hardly_came_since_may_still_be_turned_away(owner, site):  # noqa: F811
    bring(owner, site, *steady(40, 1), *steady(9, 9, GPTBOT, status=403))
    asked_of = look(site, of="blocked", going={"gptbot": going(TODAY - 12 * DAY)})
    assert alerting.blocked(asked_of) == [] and asked_of.unsure == {"gptbot"}
    bring(owner, site, *steady(3, 2, GPTBOT), name="b.log")
    let_in = look(site, of="blocked", going={"gptbot": going(TODAY - 12 * DAY)})
    assert alerting.blocked(let_in) == [] and let_in.unsure == set()
    bring(owner, site, *steady(3, 2, GPTBOT, status=403), name="c.log")
    half = look(site, of="blocked", going={"gptbot": going(TODAY - 12 * DAY)})
    assert alerting.blocked(half) == [] and half.unsure == {"gptbot"}
    later = look(site, of="blocked", going={"claudebot": going(TODAY - 12 * DAY)})
    assert alerting.blocked(later) == [] and later.unsure == set()


# --- the log itself, and when they run ---------------------------------------------------------


def sent(site: dict, by_hand: bool = False, **ago_) -> None:  # noqa: F811
    """As if all there is had been sent to the address, unless it was added by hand."""
    at = timezone.now() - timedelta(**ago_)
    LogDay.objects.update(sent=not by_hand)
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
    # A file added by hand doesn't show the log is sent again.
    bring(owner, site, *steady(3, 0), name="b.log")
    assert Alert.objects.get().over is None
    sent(site, days=0)
    daily(monkeypatch)
    assert Alert.objects.get().over is not None


def test_a_log_is_not_silent_too_soon_nor_when_files_are_added_by_hand(owner, site, monkeypatch):  # noqa: F811
    bring(owner, site, *steady(20, 4))
    send(owner, "post", f"/api/sites/{site['id']}/crawler-log")
    sent(site, by_hand=True, days=4)
    daily(monkeypatch)
    assert not Alert.objects.exists()
    bring(owner, site, *steady(3, 3), name="b.log")
    sent(site, days=3)
    daily(monkeypatch)
    assert not Alert.objects.exists()


def test_a_log_with_days_nobody_came_is_given_longer(owner, site, monkeypatch):  # noqa: F811
    send(owner, "post", f"/api/sites/{site['id']}/crawler-log")
    # Nobody came for 2 days in a row, twice.
    days = [day for day in range(30, 4, -1) if day not in (20, 19, 13, 12)]
    bring(owner, site, *[line for day in days for line in steady(day, day)])
    sent(site, days=5)
    daily(monkeypatch)
    assert not Alert.objects.exists()


def test_only_what_is_sent_to_the_address_marks_a_day_as_sent(owner, site):  # noqa: F811
    bring(owner, site, *steady(2, 2))
    assert list(LogDay.objects.values_list("sent", flat=True)) == [False]
    log = send(owner, "post", f"/api/sites/{site['id']}/crawler-log").json()
    assert post(log, text(*steady(1, 1))).status_code < 300
    count()
    assert dict(LogDay.objects.values_list("day", "sent")) == {TODAY - 2 * DAY: False, TODAY - DAY: True}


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
