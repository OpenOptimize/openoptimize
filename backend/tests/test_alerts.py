"""Keeping alerts for as long as a problem lasts (docs/decisions/0210). The source and the checks here
are made up: a new check's own tests can copy them."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest
from django.db import transaction
from django.utils import timezone
from ninja import Field, Schema

from accounts.models import User, Workspace, hold_workspace
from alerts import changes, groups, registry, runs
from alerts.models import Alert, SiteCheck
from alerts.registry import LOOK, CannotSay, Figure, Found, Item, Point, What
from briefs import jobs
from briefs.models import Job
from googledata import figures, properties, upkeep
from googledata.models import Property, SearchDay, SiteProperty
from sites.models import Site

from .helpers import send
from .test_google_connection import connect
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    D1,
    D2,
    WWW,
    error,
    fake,
    fetch,
    site_for,
    use,
)
from .test_search_console_automatic import ROW, next_look

pytestmark = pytest.mark.django_db(transaction=True)

MONDAY = date(2026, 6, 1)
DAY = timedelta(days=1)
S = Alert.Status


class Limits(Schema):
    percent: float = Field(default=20, gt=0, le=100, title="Fell by at least (%)")
    least: int = Field(default=10, ge=1, title="Fewest clicks lost")


@dataclass
class Made:
    """A source with a day, and what its one check finds."""

    day: date | None = MONDAY
    found: Callable[[registry.Look], list[Found]] = lambda look: []
    looks: list[registry.Look] = field(default_factory=list)

    def finds(self, *subjects: str, **extra) -> None:
        self.found = lambda look: [Found("Clicks fell", LOOK, subject=s, **extra) for s in subjects]


@pytest.fixture
def made(monkeypatch) -> Iterator[Made]:
    monkeypatch.setattr(registry, "SOURCES", {})
    monkeypatch.setattr(registry, "CHECKS", {})
    made = Made()

    def check(look: registry.Look) -> list[Found]:
        made.looks.append(look)
        return made.found(look)

    registry.source("made", "Made up", lambda workspace, site_id: made.day)
    registry.register("made.fell", "Clicks fell", Limits, check, source="made")
    return made


@pytest.fixture
def site(owner) -> Site:
    return Site.objects.get(id=site_for(owner))


@contextmanager
def held(site: Site) -> Iterator[None]:
    """A transaction that holds the workspace first, as everything that changes it does."""
    with transaction.atomic():
        hold_workspace(site.workspace_id)
        yield


def go(site: Site, brought: bool = True) -> None:
    """The source has been looked at, and the worker has done what follows."""
    with held(site):
        runs.queue(site.workspace, [site.id], "made", brought=brought)
    work()


def again(site: Site) -> None:
    with held(site):
        runs.again(site.workspace, site.id)
    work()


def work() -> None:
    while jobs.run_next(jobs.ALERT_KINDS):
        pass
    assert not Job.objects.filter(kind=runs.JOB_KIND, status=Job.Status.FAILED).exists()


def next_day(made: Made, site: Site, *subjects: str, **extra) -> None:
    made.day += DAY
    made.finds(*subjects, **extra)
    go(site)


def only() -> Alert:
    return Alert.objects.get()


def mark(site: Site, status: str, until=None) -> int:
    with held(site):
        ids = list(Alert.objects.values_list("id", flat=True))
        return changes.mark(site.workspace, User.objects.earliest("created"), ids, status, until)


def save(site: Site, on: bool = True, **limits) -> SiteCheck:
    with held(site):
        return changes.save(site.workspace, site.id, "made.fell", on, limits)


def ago(alert_field: str, **delta) -> None:
    Alert.objects.update(**{alert_field: timezone.now() - timedelta(**delta)})


# --- registering ---------------------------------------------------------------------------


def test_a_check_needs_a_good_name_a_source_and_a_default_for_each_setting(made):
    def run(look):
        return []

    class NoDefault(Schema):
        percent: float

    class Switch(Schema):
        loud: bool = True

    with pytest.raises(ValueError, match="can't name"):
        registry.register("Clicks fell", "x", Limits, run, source="made")
    with pytest.raises(ValueError, match="Add the source"):
        registry.register("made.other", "x", Limits, run, source="nowhere")
    # The form for a site has a number box for each, and nothing else.
    with pytest.raises(ValueError, match="has to be a number"):
        registry.register("made.other", "x", Switch, run, source="made")
    with pytest.raises(ValueError, match="two checks"):
        registry.register("made.fell", "x", Limits, run, source="made")
    with pytest.raises(ValueError):
        registry.register("made.other", "x", NoDefault, run, source="made")
    assert list(registry.CHECKS) == ["made.fell"]


# --- when it runs --------------------------------------------------------------------------


def test_a_check_runs_once_for_each_new_day(made, site):
    go(site)
    go(site)
    assert [look.day for look in made.looks] == [MONDAY]
    # Three days came in together: it is asked about the newest.
    made.day = MONDAY + 3 * DAY
    go(site)
    assert [look.day for look in made.looks] == [MONDAY, MONDAY + 3 * DAY]
    # What the site takes from the source changed.
    again(site)
    assert len(made.looks) == 3
    # One far behind can bring an older day, which was answered for already.
    made.day = MONDAY
    go(site)
    assert len(made.looks) == 3


def test_a_day_that_may_be_half_in_is_left_until_it_is_whole(made, site):
    go(site, brought=False)
    assert made.looks == []
    go(site)
    assert len(made.looks) == 1


def test_what_is_still_to_come_ends_nothing(made, site, monkeypatch):
    def to_come(workspace, site_id):
        raise CannotSay("The first import hasn't finished.")

    made.finds("a")
    go(site)
    monkeypatch.setitem(registry.SOURCES, "made", registry.Source("made", "Made up", to_come))
    again(site)
    row = SiteCheck.objects.get()
    assert (only().status, row.day, row.unsure) == (S.OPEN, None, "The first import hasn't finished.")


def test_an_answer_from_before_the_source_changed_is_thrown_away(made, site):
    def meanwhile(look):
        if len(made.looks) == 1:
            with held(site):
                runs.again(site.workspace, site.id)
            return [Found("By the old figures", LOOK)]
        return []

    made.found = meanwhile
    go(site)
    assert len(made.looks) == 2 and not Alert.objects.exists()


def test_a_check_waits_for_a_first_day_unless_it_is_about_the_source(made, site):
    about = []
    registry.register(
        "made.stopped", "Stopped", Limits, lambda k: about.append(k.day) or [], source="made", every_look=True
    )
    made.day = None
    go(site)
    go(site)
    assert (made.looks, about) == ([], [None, None])


def test_a_site_or_source_that_is_gone_is_nothing_to_do(made, site):
    with held(site):
        runs.queue(site.workspace, [site.id], "nowhere")
        runs.queue(site.workspace, [site.workspace_id], "made", brought=False)
    work()
    assert made.looks == []


# --- an alert's life -----------------------------------------------------------------------


def test_the_same_problem_updates_its_alert(made, site):
    made.finds(
        "a",
        what="Compared with the week before.",
        figures=[Figure("Clicks", 40, 90)],
        items=[Item(What.PAGE, "https://example.com/a", [Figure("Clicks", 1, 5)], page=site.id)],
        series=[Point(MONDAY, 3), Point(MONDAY + DAY, None)],
        series_name="Clicks",
        began=MONDAY - DAY,
    )
    go(site)
    first = only()
    assert (first.status, first.severity, first.began, first.day) == (
        S.OPEN,
        "look",
        MONDAY - DAY,
        MONDAY,
    )
    assert first.figures == [{"name": "Clicks", "now": 40, "before": 90, "unit": "", "better": ""}]
    assert first.items[0]["page"] == str(site.id) and first.items_total == 1
    points = [{"day": "2026-06-01", "value": 3}, {"day": "2026-06-02", "value": None}]
    assert first.series == {"name": "Clicks", "unit": "", "points": points}
    next_day(made, site, "a", figures=[Figure("Clicks", 30, 90)], began=MONDAY + DAY)
    again = only()
    assert again.id == first.id and again.figures[0]["now"] == 30
    assert (again.began, again.day, again.created) == (MONDAY - DAY, MONDAY + DAY, first.created)


def test_it_resolves_by_itself_once_over(made, site):
    made.finds("a", "b")
    go(site)
    next_day(made, site, "b")
    assert dict(Alert.objects.values_list("subject", "status")) == {"a": S.RESOLVED, "b": S.OPEN}
    gone = Alert.objects.get(subject="a")
    assert gone.over and gone.changed_by is None


def test_one_that_soon_comes_back_is_the_same_and_a_later_one_is_new(made, site):
    made.finds("a")
    go(site)
    next_day(made, site)
    next_day(made, site, "a")
    assert (only().status, only().over, only().returned) == (S.OPEN, None, 1)
    next_day(made, site)
    ago("over", days=8)
    next_day(made, site, "a")
    assert sorted(Alert.objects.values_list("status", "returned")) == [(S.OPEN, 0), (S.RESOLVED, 1)]


def test_a_dismissed_alert_stays_quiet_while_it_lasts_and_if_it_soon_returns(made, site):
    made.finds("a")
    go(site)
    mark(site, S.DISMISSED)
    next_day(made, site, "a")
    assert only().status == S.DISMISSED
    next_day(made, site)
    assert only().status == S.DISMISSED and only().over
    next_day(made, site, "a")
    assert only().status == S.DISMISSED and only().over is None


def test_a_snoozed_alert_opens_again_after_its_day_if_it_is_still_there(made, site):
    made.finds("a")
    go(site)
    mark(site, S.SNOOZED, timezone.now() + timedelta(days=3))
    next_day(made, site, "a")
    assert only().status == S.SNOOZED
    ago("snoozed_until", hours=1)
    next_day(made, site, "a")
    assert (only().status, only().snoozed_until) == (S.OPEN, None)
    mark(site, S.SNOOZED, timezone.now() + timedelta(days=3))
    next_day(made, site)
    assert only().status == S.RESOLVED


def test_someone_who_says_it_is_resolved_is_believed_for_a_while(made, site):
    made.finds("a")
    go(site)
    mark(site, S.RESOLVED)
    next_day(made, site, "a")
    assert only().status == S.RESOLVED and only().changed_by
    ago("changed", days=29)
    next_day(made, site, "a")
    assert only().status == S.OPEN and only().changed_by is None


def test_an_alert_that_is_over_cannot_be_opened_or_snoozed(made, site):
    made.finds("a")
    go(site)
    with pytest.raises(changes.Refused):
        mark(site, S.SNOOZED, timezone.now() - DAY)
    next_day(made, site)
    assert mark(site, S.OPEN) == 0 and mark(site, S.SNOOZED, timezone.now() + DAY) == 0
    assert only().status == S.RESOLVED
    assert mark(site, S.DISMISSED) == 1


# --- when it can't say ---------------------------------------------------------------------


def test_what_is_unknown_opens_and_resolves_nothing(made, site):
    def cannot(look):
        raise CannotSay("Two days are missing.")

    made.finds("a")
    go(site)
    made.day += DAY
    made.found = cannot
    go(site)
    row = SiteCheck.objects.get()
    assert (only().status, row.day, row.unsure) == (S.OPEN, MONDAY, "Two days are missing.")
    # It is asked again about the same day, as the missing ones may have come.
    made.finds()
    go(site)
    row.refresh_from_db()
    assert (only().status, row.day, row.unsure) == (S.RESOLVED, MONDAY + DAY, "")


def test_one_subject_alone_can_be_unknown(made, site):
    made.finds("a", "b")
    go(site)
    made.day += DAY
    made.found = lambda look: look.unsure.add("a") or []
    go(site)
    assert dict(Alert.objects.values_list("subject", "status")) == {"a": S.OPEN, "b": S.RESOLVED}
    # So the day isn't done.
    assert (SiteCheck.objects.get().day, SiteCheck.objects.get().unsure) == (MONDAY, runs.SOME_UNSURE)
    made.finds()
    go(site)
    assert not Alert.objects.filter(status=S.OPEN).exists()


def test_a_check_is_told_what_it_found_before(made, site):
    made.finds("a", "b")
    go(site)
    mark(site, S.DISMISSED)
    next_day(made, site, "a")
    next_day(made, site)
    assert [set(look.going) for look in made.looks] == [set(), {"a", "b"}, {"a"}]
    assert made.looks[1].going["a"].since == MONDAY


@pytest.mark.parametrize("how", ["raises", "twice", "nan", "text", "missing"])
def test_a_check_that_breaks_stops_no_other_and_logs_no_figures(made, site, caplog, how):
    def breaks(look):
        raise RuntimeError("secret search 4321")

    bad = {
        "raises": breaks,
        "twice": lambda look: [Found("x", LOOK), Found("y", LOOK)],
        "nan": lambda look: [Found("x", LOOK, figures=[Figure("Clicks", float("nan"))])],
        "text": lambda look: [Found("secret\x00 4321", LOOK)],
        "missing": lambda look: [Found("secret 4321", LOOK, what=None)],
    }[how]
    other = lambda look: [Found("Fine", LOOK)]  # noqa: E731
    registry.register("made.other", "Other", Limits, other, source="made")
    made.finds("a")
    go(site)
    made.day += DAY
    made.found = bad
    with caplog.at_level(logging.INFO):
        go(site)
    row = SiteCheck.objects.get(check_name="made.fell")
    assert (row.day, row.unsure) == (MONDAY, runs.BROKE)
    assert Alert.objects.get(check_name="made.fell").status == S.OPEN
    assert Alert.objects.get(check_name="made.other").day == made.day
    assert "made.fell" in caplog.text and "secret" not in caplog.text and "4321" not in caplog.text


def test_long_subjects_and_long_lists_fit(made, site):
    long = "https://example.com/" + "a" * 3000
    items = [Item(What.SEARCH, f"search {n}") for n in range(300)]
    series = [Point(MONDAY + n * DAY, n) for n in range(600)]
    made.finds(long, long + "b", items=items, series=series)
    go(site)
    next_day(made, site, long)
    assert Alert.objects.count() == 2 and Alert.objects.filter(over=None).count() == 1
    kept = Alert.objects.get(over=None)
    made.finds(long, items=items, series=series)
    again(site)
    kept.refresh_from_db()
    assert (len(kept.items), kept.items_total, len(kept.series["points"])) == (200, 300, 500)
    assert kept.series["points"][-1]["value"] == 599


# --- settings ------------------------------------------------------------------------------


def test_only_changed_limits_are_kept_and_the_check_answers_again(made, site):
    made.found = lambda look: [Found("Fell", LOOK)] if look.settings.percent <= 20 else []
    go(site)
    row = save(site, percent=50, least=10)
    assert (row.on, row.limits, row.day) == (None, {"percent": 50.0}, None)
    work()
    assert only().status == S.RESOLVED
    # The same again asks nothing.
    save(site, percent=50)
    assert not Job.objects.filter(status=Job.Status.QUEUED).exists()


@pytest.mark.parametrize("limits", [{"percent": 0}, {"percent": "many"}, {"colour": 1}])
def test_limits_that_make_no_sense_are_refused(made, site, limits):
    with pytest.raises(changes.Refused):
        save(site, **limits)
    assert not SiteCheck.objects.exists()


def test_a_check_turned_off_ends_its_alerts_and_runs_no_more(made, site):
    made.finds("a")
    go(site)
    assert save(site, on=False).on is False
    assert only().status == S.RESOLVED
    made.looks.clear()
    next_day(made, site, "a")
    assert made.looks == []
    assert save(site).on is None
    work()
    assert only().status == S.OPEN


def test_an_answer_from_before_the_settings_changed_is_thrown_away(made, site):
    def meanwhile(look):
        if not SiteCheck.objects.exists():
            save(site, percent=50)
            return [Found("By the old limits", LOOK)]
        return []

    made.found = meanwhile
    go(site)
    assert [look.settings.percent for look in made.looks] == [20, 50]
    assert not Alert.objects.exists()


def test_alerts_end_when_the_source_has_nothing_left(made, site):
    made.finds("a")
    go(site)
    made.day = None
    go(site)
    assert only().status == S.RESOLVED and SiteCheck.objects.get().day is None


# --- whose they are ------------------------------------------------------------------------


def test_alerts_stay_in_their_workspace_and_go_with_their_site(owner, made, site):
    made.finds("a")
    go(site)
    other = Workspace.objects.create(organisation=site.workspace.organisation, name="Other")
    with transaction.atomic(), pytest.raises(changes.Gone):
        changes.mark(other, User.objects.get(), [only().id], S.DISMISSED)
    with transaction.atomic(), pytest.raises(changes.Gone):
        changes.save(other, site.id, "made.fell", False, {})
    assert only().status == S.OPEN
    assert send(owner, "delete", f"/api/sites/{site.id}").status_code in (200, 204)
    assert not Alert.objects.exists() and not SiteCheck.objects.exists()


# --- Search Console says when --------------------------------------------------------------


@pytest.fixture
def searched(owner, fake, site, monkeypatch):  # noqa: F811
    """The days a check of Search Console was asked about."""
    connect(owner, fake)
    fake.add(WWW, {D1: [ROW]})
    use(owner, str(site.id), WWW)
    monkeypatch.setattr(registry, "CHECKS", {})
    asked: list[date | None] = []
    registry.register(
        "search.every",
        "Every look",
        Limits,
        lambda look: asked.append(look.day) or [],
        source=properties.SOURCE,
        every_look=True,
    )
    work()
    asked.clear()
    return asked


def test_checks_run_when_an_import_finishes(owner, fake, site, searched):  # noqa: F811
    fetch(owner, str(site.id))
    work()
    assert searched == [D1]
    fake.rows[WWW][D2] = [ROW]
    next_look()
    work()
    assert searched[-1] == D2


def test_only_checks_of_the_source_run_when_an_import_fails(owner, fake, site, searched):  # noqa: F811
    daily = []
    registry.register("search.daily", "Daily", Limits, lambda k: daily.append(k.day) or [], source="search")
    fake.on_query = lambda body: error("forbidden")
    fetch(owner, str(site.id))
    work()
    assert searched and set(searched) == {None} and daily == []


def test_a_quiet_property_holds_no_other_back_and_a_busy_one_does(site):
    today = date(2026, 6, 30)
    busy, quiet = (
        Property.objects.create(
            workspace=site.workspace, site_url=url, level="workspace", imported_at=timezone.now()
        )
        for url in (WWW, "http://www.example.com/")
    )
    for prop in (busy, quiet):
        SiteProperty.objects.create(workspace=site.workspace, site=site, property=prop)

    def days(prop: Property, *back: int) -> None:
        SearchDay.objects.bulk_create(
            SearchDay(workspace=site.workspace, property=prop, day=today - n * DAY, imported=timezone.now())
            for n in back
        )

    days(busy, *range(30))
    days(quiet, 6)
    assert figures.whole_until(site.workspace, site.id) == today
    days(quiet, *range(7, 40))
    assert figures.whole_until(site.workspace, site.id) == today - 6 * DAY
    # Its first import is still under way, so its days say nothing yet.
    Property.objects.filter(id=quiet.id).update(imported_at=None)
    assert figures.whole_until(site.workspace, site.id) == today


def test_checks_answer_again_when_the_site_covers_something_else(owner, made, site):
    go(site)
    body = {"name": site.name, "home": site.home, "markets": [{"country": "AU", "language": "en"}]}
    assert send(owner, "put", f"/api/sites/{site.id}", body).status_code == 200
    work()
    assert len(made.looks) == 1
    body["scopes"] = [{"host": "www.example.com", "path": "/au/", "kind": "include"}]
    response = send(owner, "put", f"/api/sites/{site.id}", body)
    assert response.status_code == 200, response.content
    work()
    assert len(made.looks) == 2


def test_days_of_an_import_that_has_not_finished_do_not_count(site):
    now = timezone.now()
    prop = Property.objects.create(
        workspace=site.workspace, site_url=WWW, level="workspace", imported_at=now, status="done"
    )
    SiteProperty.objects.create(workspace=site.workspace, site=site, property=prop)
    # It has no figures at all, which is no reason to wait.
    assert upkeep.newest_day(site.workspace, site.id) is None
    for day, imported in ((MONDAY, now - DAY), (MONDAY + 3 * DAY, now + DAY)):
        SearchDay.objects.create(workspace=site.workspace, property=prop, day=day, imported=imported)
    for status in ("importing", "waiting", "stopped", "failed"):
        Property.objects.update(status=status, stage="web")
        assert upkeep.newest_day(site.workspace, site.id) == MONDAY
    Property.objects.update(stage="rest")
    assert upkeep.newest_day(site.workspace, site.id) == MONDAY + 3 * DAY
    SearchDay.objects.all().delete()
    Property.objects.update(imported_at=None)
    with pytest.raises(CannotSay, match="first import"):
        upkeep.newest_day(site.workspace, site.id)


def test_a_finished_first_import_has_the_same_day_answered_anew(made, site):
    go(site)
    with held(site):
        runs.queue(site.workspace, [site.id], "made", anew=True)
    work()
    assert len(made.looks) == 2


def test_checks_answer_again_when_the_properties_change(owner, fake, site, searched):  # noqa: F811
    fetch(owner, str(site.id))
    work()
    searched.clear()
    use(owner, str(site.id))
    work()
    assert searched == [None]


# --- many that began together --------------------------------------------------------------


def test_what_begins_in_the_same_week_is_one_alert(made, site):
    def several(*keys: str) -> None:
        made.found = lambda look: [
            Found(f"{len(held)} pages", LOOK, subject=subject, members=held)
            for subject, held in groups.grouped(look, keys).items()
        ]
        go(site)
        made.day += DAY

    def held() -> list[tuple[list[str], str]]:
        rows = Alert.objects.filter(over=None).order_by("since", "created")
        return [(sorted(a.members), a.status) for a in rows]

    several("a", "b")
    several("a", "b", "c")
    assert held() == [(["a", "b", "c"], S.OPEN)]
    # Dismissed, so what comes next is said, even in the same week.
    mark(site, S.DISMISSED)
    several("a", "c", "d")
    assert held() == [(["a", "c"], S.DISMISSED), (["d"], S.OPEN)]
    made.day += 7 * DAY
    several("a", "d", "e")
    assert held() == [(["a"], S.DISMISSED), (["d"], S.OPEN), (["e"], S.OPEN)]
    several("e")
    assert held() == [(["e"], S.OPEN)]


def test_one_that_soon_comes_back_goes_to_the_alert_it_was_in(made, site):
    def several(*keys: str) -> None:
        made.found = lambda look: [
            Found("Pages", LOOK, subject=subject, members=held)
            for subject, held in groups.grouped(look, keys).items()
        ]
        go(site)
        made.day += DAY

    def held() -> list[tuple[list[str], str, bool]]:
        rows = Alert.objects.order_by("created")
        return [(sorted(a.members), a.status, a.over is None) for a in rows]

    several("a", "b")
    mark(site, S.DISMISSED)
    several("b")
    several("a", "b")
    assert held() == [(["a", "b"], S.DISMISSED, True)]
    # The whole of it, for a day. What is new beside it is still said.
    several()
    several("a", "c")
    assert held() == [(["a"], S.DISMISSED, True), (["c"], S.OPEN, True)]
    # A good while later it is a new problem.
    several("c")
    ago("over", days=8)
    Alert.objects.filter(subject="2026-06-01").update(left={})
    Alert.objects.exclude(subject="2026-06-01").update(over=None)
    made.day += 8 * DAY
    several("a", "c")
    assert held()[-1] == (["a"], S.OPEN, True)


def test_new_ones_never_land_in_an_alert_that_just_ended_the_same_day(made, site):
    def finds(*keys: str) -> None:
        made.found = lambda look: [
            Found("Pages", LOOK, subject=subject, members=held)
            for subject, held in groups.grouped(look, keys).items()
        ]

    finds("a")
    go(site)
    mark(site, S.DISMISSED)
    finds()
    again(site)
    finds("b")
    again(site)
    assert Alert.objects.get(over=None).members == ["b"]
    assert Alert.objects.get(over=None).status == S.OPEN
