"""Google's search updates and what each did to clicks: docs/decisions/0171. The feed here is made up in the
shape Google's has, and so is every figure."""

import json
import math
import random
from datetime import date, timedelta

import httpx
import pytest
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.management.commands import runworker
from changes import compare, updates
from changes.models import GoogleUpdate, UpdateFeed
from engine import fetch as reader
from sites.models import Site

from .test_chart_marks import marks
from .test_google_connection import connect
from .test_search_console import D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

DAY = timedelta(days=1)
FIRST = date(2026, 1, 1)
KNOWN = updates.KNOWN


def notice(when: str, text: str) -> dict:
    return {"created": when, "modified": when, "when": when, "text": text, "status": updates.UPDATE}


def incident(uid: str, begin: str, end: str | None, *notices: dict, **more) -> dict:
    return {
        "id": uid,
        "begin": begin,
        "created": notices[0]["when"] if notices else begin,
        "external_desc": f"{uid} update",
        "updates": list(notices)[::-1],
        "status_impact": updates.UPDATE,
        "affected_products": [{"title": "Ranking", "id": updates.RANKING}],
        **({"end": end} if end else {}),
        **more,
    }


def released(uid: str, when: str) -> dict:
    return incident(uid, when, None, notice(when, "Released it."))


def parsed(*incidents) -> list[tuple]:
    return [(u.id, u.start, u.end) for u in updates.parse(json.dumps(incidents).encode())]


@pytest.fixture(autouse=True)
def only_made_up(monkeypatch):
    monkeypatch.setattr(updates, "KNOWN", ())


# --- reading the feed -----------------------------------------------------------------------


def test_an_update_has_googles_own_days():
    released = notice("2026-03-10T03:00:05+00:00", "Released the update, which may take 2 weeks.")
    done = notice("2026-03-21T06:59:00+00:00", "The rollout was complete as of March 20, 2026.")
    # Both are still the day before in California.
    said = parsed(incident("a", "2026-03-10T03:00:00+00:00", "2026-03-21T06:59:00+00:00", released, done))
    assert said == [("a", date(2026, 3, 9), date(2026, 3, 20))]


def test_one_only_announced_has_not_begun():
    early = notice(
        "2026-03-10T18:00:00+00:00", "Preannounced the update. It is scheduled to be released in May."
    )
    assert parsed(incident("a", "2026-03-10T17:00:00+00:00", None, early)) == [("a", None, None)]
    alone = notice("2026-03-10T18:00:00+00:00", "The update will be released on March 18, 2026.")
    assert parsed(incident("a", "2026-03-10T17:00:00+00:00", None, alone)) == [("a", None, None)]


def test_one_announced_first_begins_when_it_was_released():
    early = notice("2026-03-10T18:00:00+00:00", "Preannounced the update.")
    dated = notice(
        "2026-03-30T18:00:00+00:00",
        "Released the <https://a.example/a.b> update on March 18, 2026. Also.",
    )
    plain = notice("2026-03-19T18:00:00+00:00", "Released the update.")
    begin, end = "2026-03-10T17:00:00+00:00", "2026-04-02T18:00:00+00:00"
    assert parsed(incident("a", begin, end, early, dated), incident("b", begin, None, early, plain)) == [
        ("a", date(2026, 3, 18), date(2026, 4, 2)),
        ("b", date(2026, 3, 19), None),
    ]


@pytest.mark.parametrize(
    ("text", "start"),
    [
        ("Released the update on Mar 18, 2026.", date(2026, 3, 18)),
        ("Released the update, with rollout ending on April 5, 2026.", date(2026, 3, 19)),
        ("Released the update on March 18, 2062.", date(2026, 3, 19)),
        ("Released the update on March 18, 2025.", date(2026, 3, 19)),
        ("We released the update.", date(2026, 3, 19)),
        ("Released the update. More will be released in the coming weeks.", date(2026, 3, 19)),
        ("The update has been released.", date(2026, 3, 19)),
        ("The update will be released soon.", None),
    ],
)
def test_a_release_is_read_however_it_is_worded(text, start):
    early = notice("2026-03-10T18:00:00+00:00", "Preannounced the update.")
    begin = "2026-03-10T17:00:00+00:00"
    said = parsed(incident("a", begin, None, early, notice("2026-03-19T18:00:00+00:00", text)))
    assert said == [("a", start, None)]


def test_what_is_not_an_update_or_cannot_be_read_is_left_out():
    released = notice("2026-03-10T18:00:00+00:00", "Released the update.")
    begin = "2026-03-10T17:00:00+00:00"
    assert parsed(
        incident("outage", begin, None, released, status_impact="SERVICE_DISRUPTION"),
        incident("serving", begin, None, released, affected_products=[{"title": "Serving", "id": "x"}]),
        incident("odd", "not a day", None),
        {"id": "empty"},
        "not one at all",
        incident("half", begin, None, released, external_desc="\ud800"),
        incident("good", begin, None, released),
        incident("good", begin, None, released),
    ) == [("good", date(2026, 3, 10), None)]
    with pytest.raises(ValueError):
        updates.parse(b'{"error": 1}')


@pytest.mark.django_db
def test_the_feed_is_read_when_due_and_nothing_is_forgotten(owner, monkeypatch, settings):
    asked = []
    feed = [
        incident("a", "2026-03-10T17:00:00+00:00", None, notice("2026-03-10T17:00:00+00:00", "Released it."))
    ]

    def answer(url, **kwargs):
        asked.append(url)
        if isinstance(feed, Exception):
            raise feed
        return json.dumps(feed).encode(), url, "application/json"

    monkeypatch.setattr(reader, "read_site_file", answer)
    assert not updates.read() and not asked  # an install with no site has nothing to mark
    Site.objects.create(
        workspace=Workspace.objects.get(), name="A", home="https://a.example/", is_default=True
    )
    settings.SEARCH_UPDATES = False
    assert not updates.read() and not asked
    settings.SEARCH_UPDATES = True
    assert updates.read() and not updates.read()
    assert asked == [updates.FEED]
    assert GoogleUpdate.objects.get(id="a").end is None

    # The next time it is over, and another has taken its place at the end of the list.
    feed = [
        incident("b", "2026-05-10T17:00:00+00:00", None, notice("2026-05-10T17:00:00+00:00", "Released it."))
    ]
    UpdateFeed.objects.update(due=timezone.now())
    assert updates.read()
    assert set(GoogleUpdate.objects.values_list("id", flat=True)) == {"a", "b"}

    # So deep that reading it runs out of room. The worker carries on.
    monkeypatch.setattr(reader, "read_site_file", lambda url, **_: (b"[" * 900_000, url, "application/json"))
    UpdateFeed.objects.update(due=timezone.now())
    assert not updates.read() and UpdateFeed.objects.get().failed
    monkeypatch.setattr(reader, "read_site_file", answer)

    feed = httpx.ConnectTimeout("no")
    UpdateFeed.objects.update(due=timezone.now())
    assert not updates.read()
    row = UpdateFeed.objects.get()
    assert row.failed and row.read and row.due > timezone.now()
    assert GoogleUpdate.objects.count() == 2


def test_the_worker_looks_for_updates():
    assert updates.read in jobs.HOUSEKEEPING


@pytest.mark.django_db
def test_one_last_read_while_rolling_out_ends_when_it_is_known_to_have(monkeypatch):
    monkeypatch.setattr(updates, "KNOWN", (("a", "A", FIRST, FIRST + DAY * 9),))
    GoogleUpdate.objects.create(id="a", name="A", start=FIRST, end=None)
    assert [u.end for u in updates.known()] == [FIRST + DAY * 9]


def test_a_chore_that_fails_does_not_stop_the_work(monkeypatch):
    ran = []
    monkeypatch.setattr(jobs, "HOUSEKEEPING", [lambda: 1 / 0, lambda: ran.append(1)])
    monkeypatch.setattr(jobs, "requeue_stale", lambda kinds: None)
    monkeypatch.setattr(jobs, "run_next", lambda kinds, skip: False)
    monkeypatch.setattr(runworker, "close_old_connections", lambda: None)
    runworker.work(None, True)
    assert ran == [1]


def test_what_was_known_before_the_feed_is_whole():
    ids = [uid for uid, *_ in KNOWN]
    assert len(set(ids)) == len(ids) > 20
    assert all(start <= end for _, _, start, end in KNOWN)


# --- whether clicks changed -----------------------------------------------------------------


def made_up(effect: float = 0, seed: int = 1, level: int = 200, days: int = 400) -> dict[date, int]:
    """A site with quiet weekends, whose clicks change by `effect` over days 200 to 213."""
    rng = random.Random(seed)
    clicks = {}
    for n in range(days):
        mean = level * [1, 1.05, 1.05, 1, 0.9, 0.6, 0.65][n % 7]
        mean *= 1 + effect * min(max((n - 199) / 14, 0), 1)
        clicks[FIRST + DAY * n] = max(0, round(rng.gauss(mean, 1.5 * math.sqrt(mean))))
    return clicks


START, END = FIRST + DAY * 200, FIRST + DAY * 213
LAST = FIRST + DAY * 399


def judged(clicks, last=LAST):
    return compare.judge({day: n for day, n in clicks.items() if day <= last}, START, END, last)


def test_the_weeks_compared_are_whole_and_leave_out_the_update():
    around = compare.windows(START, END, LAST)
    assert around is not None
    assert around.before == (START - DAY * 28, START - DAY)
    assert around.after == (END + DAY, END + DAY * 28)
    assert compare.windows(START, END, END + DAY * 27) is None
    assert compare.windows(START, END, END + DAY * 28) == around


def test_a_change_that_happened_is_found():
    assert [judged(made_up(-0.2, seed)).state for seed in range(5)] == ["down"] * 5
    assert [judged(made_up(0.25, seed)).state for seed in range(5)] == ["up"] * 5
    found = judged(made_up(-0.2))
    assert found.change == pytest.approx(-0.2, abs=0.04)
    assert found.ordinary is not None and found.ordinary.low > found.change


def test_no_change_is_said_to_be_none_nearly_every_time():
    states = [judged(made_up(0, seed)).state for seed in range(60)]
    assert states.count("none") >= 52 and set(states) <= {"none", "up", "down"}


def test_it_says_when_it_cannot_tell():
    clicks = made_up(-0.2)
    assert judged(clicks, END + DAY * 27).state == "early"
    assert judged(made_up(-0.2, level=1)).state == "few"
    gap = {day: n for day, n in clicks.items() if day != END + DAY * 3}
    assert judged(gap).state == "missing" and judged(gap).change is None
    new = {day: n for day, n in clicks.items() if day >= START - DAY * 40}
    assert judged({d: n for d, n in new.items() if d <= END + DAY * 40}, END + DAY * 40).state == "short"
    assert compare.judge(dict.fromkeys(clicks, 0), START, END, LAST).state == "few"
    assert compare.judge({}, START, END, LAST).state == "missing"


def test_a_growing_site_that_grows_less_is_below_what_is_ordinary():
    clicks = {FIRST + DAY * n: round(200 * 1.03 ** (n / 7) * (0.9 if n >= 200 else 1)) for n in range(400)}
    found = judged(clicks)
    assert found.state == "down" and found.change is not None and found.change > 0


def test_a_big_rise_once_does_not_make_a_big_fall_ordinary():
    clicks = {day: round(n * (2.5 if day >= FIRST + DAY * 90 else 1)) for day, n in made_up(-0.3).items()}
    assert judged(clicks).state == "down"


def test_an_ordinary_change_never_holds_the_one_being_judged():
    # Nothing ever moves but this, so any comparison with it in would not be nought.
    clicks = {FIRST + DAY * n: 100 if n < 200 else 50 for n in range(400)}
    around = compare.windows(START, END, LAST)
    assert around is not None
    others = compare.ordinary(clicks, around)
    assert len(others) > compare.ORDINARY_LEAST and set(others) == {0.0}


# --- on a site ------------------------------------------------------------------------------

NOW = date(2026, 11, 3)


@pytest.mark.django_db(transaction=True)
def test_updates_are_marked_for_the_whole_site(fixture_site, place):  # noqa: F811
    owner, site, _, _ = fixture_site
    GoogleUpdate.objects.create(id="now", name="An update", start=NOW, end=None)
    GoogleUpdate.objects.create(id="later", name="Announced", announced=NOW)
    found = marks(owner, site)
    assert [(m["kind"], m["id"], m["end"], m["whole_site"]) for m in found] == [("update", "now", None, True)]
    # What an update did is a Search Console figure, so not everyone who sees the mark sees that.
    mel = _login("mel@example.com")
    assert [m["id"] for m in marks(mel, site)] == ["now"]
    assert mel.get(f"/api/sites/{site['id']}/search-updates").status_code == 403


@pytest.mark.django_db(transaction=True)
def test_each_update_is_judged_on_the_sites_own_clicks(owner, fake, monkeypatch):  # noqa: F811
    monkeypatch.setattr(compare, "WEEKS", 1)  # so that a month of figures is enough
    connect(owner, fake)
    row = (f"{WWW}guide", "gutters", "aus", 9, 90, 3.0, "MOBILE", ())
    fake.add(WWW, {D3 - DAY * n: [row] for n in range(28)})
    site_id = site_for(owner)
    use(owner, site_id, WWW)
    fetch(owner, site_id)
    for uid, start, end in (
        ("old", D3 - DAY * 90, D3 - DAY * 80),
        ("whole", D3 - DAY * 14, D3 - DAY * 10),
        ("beside", D3 - DAY * 8, D3 - DAY * 7),
        ("fresh", D3 - DAY * 5, D3 - DAY * 3),
        ("running", D3 - DAY, None),
        ("announced", None, None),
    ):
        GoogleUpdate.objects.create(id=uid, name=uid, start=start, end=end, announced=D3)
    GoogleUpdate.objects.create(id="called off", name="x", announced=date(2025, 11, 1))
    said = owner.get(f"/api/sites/{site_id}/search-updates")
    assert said.status_code == 200, said.content
    found = {u["id"]: u for u in said.json()["updates"]}
    # One that was over before the figures begin has nothing to be judged on.
    assert list(found) == ["announced", "running", "fresh", "beside", "whole"]
    assert [found[uid]["state"] for uid in ("announced", "running", "fresh")] == [
        "announced",
        "running",
        "early",
    ]
    assert found["fresh"]["ready"] == (D3 + DAY * 4).isoformat()
    whole = found["whole"]
    # A month is too little to know what this site's clicks ordinarily do.
    assert (whole["state"], whole["change"]) == ("short", 0)
    assert whole["clicks_before"] == whole["clicks_after"] == 9 * 7
    assert "beside" in whole["also"] and "announced" not in whole["also"]
