"""What a change to some pages did to clicks: docs/decisions/0173. Every figure is made up, and what was
done to it is known."""

import math
import random
from datetime import UTC, date, datetime, time, timedelta

import pytest

from briefs.models import DraftVersion
from changes import effect, updates
from changes.models import GoogleUpdate, PageVersion, SeoTest, SeoTestPage
from googledata.models import PageDay
from publishing.models import PublishAttempt
from sites.models import Page, PageUrl

from .helpers import send
from .test_chart_marks import at, changes, marks, post  # noqa: F401 - a fixture
from .test_google_connection import connect
from .test_performance_screen import own_page
from .test_search_console import D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

DAY = timedelta(days=1)
FIRST = date(2025, 1, 1)


@pytest.fixture(autouse=True)
def no_updates(monkeypatch):
    monkeypatch.setattr(updates, "KNOWN", ())


# --- the statistics -------------------------------------------------------------------------


def made_up(seed: int, changed: date, days: int, *, level=40.0, by=0.0, pages=10, everyone=0.0):
    """Pages that share a season and each wander a little, and the first of them, changed by `by`.
    `everyone` is what else happened that day, to all of them."""
    luck = random.Random(seed)
    sides = []
    for n in range(pages + 1):
        drift, clicks = 0.0, {}
        for d in range(days):
            day = FIRST + DAY * d
            if d % 7 == 0:
                drift = 0.9 * drift + luck.gauss(0, 0.04)
            size = level * math.exp(drift + 0.2 * math.sin(d / 58)) * (0.7 if day.weekday() > 4 else 1)
            if day > changed:
                size *= (1 + everyone) * (1 + by if n == 0 else 1)
            clicks[day] = max(0, round(luck.gauss(size, math.sqrt(size))))
        sides.append(clicks)
    return sides[0], sides[1:]


def judged(seed=1, weeks=4, before=52, **how) -> effect.Effect:
    changed = FIRST + DAY * 7 * before
    days = 7 * before + 1 + 7 * weeks
    tested, others = made_up(seed, changed, days, **how)
    return effect.judge([tested], others, set(tested), changed, weeks, max(tested))


def test_the_weeks_compared_are_whole_and_leave_out_the_day():
    plan = effect.plan(date(2025, 3, 12), 2, date(2025, 1, 1))
    assert plan.before == (date(2025, 2, 26), date(2025, 3, 11))
    assert plan.after == (date(2025, 3, 13), date(2025, 3, 26))
    assert plan.history[0] == (date(2025, 1, 1), date(2025, 1, 7)) and len(plan.history) == 10
    assert plan.history[-1][1] == plan.before[1]


@pytest.mark.parametrize("by", [0.4, -0.4])
def test_a_real_change_is_found_and_its_size_is_in_the_range(by):
    found = [judged(seed, by=by) for seed in range(60)]
    assert sum(e.state == ("up" if by > 0 else "down") for e in found) >= 57
    assert sum(e.low <= by <= e.high for e in found) >= 54


def test_no_change_is_said_to_be_none_nearly_every_time():
    found = [judged(seed) for seed in range(100)]
    assert sum(e.state == "none" for e in found) >= 92
    # Everything falling at once, as in a Google update, isn't the change's doing.
    fell = [judged(seed, everyone=-0.4) for seed in range(100)]
    assert sum(e.state == "none" for e in fell) >= 92
    assert all(e.similar < -0.2 for e in fell)


def test_one_similar_page_that_jumps_decides_nothing():
    changed = FIRST + DAY * 364
    wrong = 0
    for seed in range(40):
        tested, others = made_up(seed, changed, 393, pages=5)
        others[0] = {day: n * (20 if day > changed else 1) for day, n in others[0].items()}
        wrong += effect.judge([tested], others, set(tested), changed, 4, max(tested)).state != "none"
    assert wrong <= 4


def test_it_says_when_it_cannot_tell():
    changed = FIRST + DAY * 364
    tested, others = made_up(1, changed, 393)
    known, last = set(tested), max(tested)

    def state(tested=tested, others=others, known=known, last=last):
        return effect.judge([tested], others, known, changed, 4, last)

    assert state().state == "none"
    assert state(last=last - DAY).state == "early" and state(last=last - DAY).low is None
    assert state(known=known - {changed + DAY}).state == "missing"
    # The day of the change is in neither side, and one a year ago only costs its own weeks.
    assert state(known=known - {changed}).state == "none"
    gap = state(known=known - {FIRST + DAY * 9})
    assert (gap.state, gap.weeks) == ("none", 51)
    assert state(others=others[:4]).state == "alone"
    assert state(tested=dict.fromkeys(tested, 1)).state == "few"
    assert effect.judge([tested], others, set(), changed, 4, last).state == "missing"
    short = judged(before=11)
    assert (short.state, short.low) == ("short", None) and short.before and short.similar is not None
    assert judged(before=12).state != "short"


def test_a_new_page_is_judged_from_when_it_began():
    """The weeks before it was there aren't weeks of no clicks, which would make its launch ordinary."""
    changed = FIRST + DAY * 364

    def young(seed, weeks, by=0.0):
        tested, others = made_up(seed, changed, 393, by=by)
        began = changed - DAY * 7 * weeks
        return {day: n for day, n in tested.items() if day >= began}, others, set(tested)

    def state(tested, others, known):
        return effect.judge([tested], others, known, changed, 4, max(known))

    found = [state(*young(seed, 26, by=0.4)) for seed in range(40)]
    assert sum(e.state == "up" for e in found) >= 33 and {e.weeks for e in found} == {26}
    assert sum(state(*young(seed, 26)).state == "none" for seed in range(40)) >= 36
    # Too new, or new in the very weeks compared.
    for weeks in (11, 2, 0):
        tested, others, known = young(1, weeks)
        said = state(tested, others, known)
        assert (said.state, said.weeks, said.low) == ("short", weeks, None)
    # A similar page counts only for the weeks it was there, and too few of those is too few.
    tested, others, known = young(1, 52)
    late = [{day: n for day, n in page.items() if day >= changed - DAY * 21} for page in others]
    assert state(tested, late, known).state == "alone"
    assert state(tested, [*others[:5], *late[5:]], known) == state(tested, others[:5], known)


def test_missing_days_leave_fewer_weeks_to_go_by():
    """Comparisons that share weeks say the same thing twice, so they don't count as two."""
    changed = FIRST + DAY * 7 * 16
    tested, others = made_up(1, changed, 7 * 16 + 29)
    known = set(tested)
    assert effect.judge([tested], others, known, changed, 4, max(known)).state != "short"
    gap = known - {FIRST + DAY * 7 * 8}
    assert effect.judge([tested], others, gap, changed, 4, max(known)).state == "short"


def test_similar_pages_are_the_nearest_in_clicks_before_and_the_same_each_time():
    others = {"far": 1000, "near": 110, "nearer": 95, "none": 0, "small": 26, "tiny": 20}
    assert effect.similar({"a": 100}, others) == ["nearer", "near", "small"]
    assert effect.similar({"a": 100}, dict(reversed(others.items()))) == ["nearer", "near", "small"]
    # One known not to have changed goes before one nobody looked at.
    assert effect.similar({"a": 100}, others, {"small"}) == ["small", "nearer", "near"]
    # Each tested page has its share.
    assert effect.similar({"a": 100, "b": 1000}, others) == ["nearer", "far", "near", "small"]
    # Nothing says how a page like it moved if it had stopped before the weeks compared, or began in them.
    lately = {"a": 10, "far": 90, "near": 0, "nearer": 95, "small": 6}
    assert effect.similar({"a": 100}, others, lately=lately) == ["small"]
    assert len(effect.similar({"a": 100}, {n: 100 for n in range(50)})) == effect.SIMILAR_MOST


# --- on a site ------------------------------------------------------------------------------

CHANGED = D3 - DAY * 14


def start(client, site, status=201, **given):
    asked = {"name": "New titles", "weeks": 2, "changed": CHANGED.isoformat(), "pages": []} | given
    said = send(client, "post", f"/api/sites/{site}/seo-tests", asked)
    assert said.status_code == status, said.content
    return said.json()


def result(client, site, test):
    said = client.get(f"/api/sites/{site}/seo-tests/{test['id']}")
    assert said.status_code == 200, said.content
    return said.json()


def noon(day: date) -> datetime:
    return datetime.combine(day, time(20), UTC)


@pytest.fixture
def figured(owner, fake):  # noqa: F811
    """A site with nine pages and 60 days of clicks, the first of them half as many again since."""
    connect(owner, fake)
    luck = random.Random(3)
    days = {}
    for n in range(60):
        day = D3 - DAY * n
        rows = []
        for p in range(9):
            clicks = 40 + p + luck.randint(-4, 4) + (25 if p == 0 and day > CHANGED else 0)
            rows.append((f"{WWW}p{p}", "gutters", "aus", clicks, 900, 3.0, "MOBILE", ()))
        days[day] = rows
    fake.add(WWW, days)
    site = site_for(owner)
    pages = [own_page(site, f"{WWW}p{p}") for p in range(9)]
    use(owner, site, WWW)
    fetch(owner, site, months=3)
    return owner, site, pages


def version(page: Page, site, *, found: date, seen: date, since: date | None = None, changed=()):
    return PageVersion.objects.create(
        workspace=page.workspace,
        page=page,
        found=noon(found),
        seen=noon(seen),
        since=noon(since) if since else None,
        changed=list(changed),
        address=page.address,
    )


@pytest.mark.django_db(transaction=True)
def test_a_test_is_judged_against_the_sites_own_similar_pages(figured):
    owner, site, pages = figured
    test = start(owner, site, pages=[str(pages[0].id)])
    assert test["ready"] == D3.isoformat() and test["over"] is True
    found = result(owner, site, test)
    assert found["state"] == "up" and 0.2 < found["low"] < 0.62 < found["high"] < 1.2
    assert found["before"] == {
        "start": (CHANGED - DAY * 14).isoformat(),
        "end": (CHANGED - DAY).isoformat(),
    }
    assert found["now"]["clicks"] > found["was"]["clicks"] > 14 * 35
    assert found["was"]["position"] == 3.0 and found["was"]["impressions"] == 900 * 14
    assert abs(found["similar_change"]) < 0.1
    assert [p["page"]["id"] for p in found["pages"]] == [str(pages[0].id)]
    # Nobody read them on both sides, and it says so.
    assert len(found["similar"]) == 8 == found["unread"]


@pytest.mark.django_db(transaction=True)
def test_pages_that_changed_too_are_not_compared_with(figured):
    owner, site, pages = figured
    before, after = CHANGED - DAY * 20, D3
    version(pages[1], site, found=before, seen=after)
    # Changed in those weeks, or at some time between two reads that these weeks are part of.
    version(pages[2], site, found=CHANGED - DAY * 3, seen=after, since=before, changed=["title"])
    version(pages[3], site, found=CHANGED - DAY * 40, seen=after, since=before, changed=["title"])
    start(owner, site, name="Other", pages=[str(pages[4].id)], changed=(CHANGED + DAY).isoformat())
    start(owner, site, name="Long ago", pages=[str(pages[5].id)], changed=(CHANGED - DAY * 30).isoformat())
    GoogleUpdate.objects.create(id="u", name="May update", start=CHANGED + DAY * 2, end=CHANGED + DAY * 4)
    GoogleUpdate.objects.create(id="v", name="Old update", start=CHANGED - DAY * 40, end=CHANGED - DAY * 30)
    # What the tested page did besides: the change itself is no other change.
    version(pages[0], site, found=CHANGED + DAY, seen=CHANGED + DAY, since=before, changed=["text"])
    version(pages[0], site, found=CHANGED + DAY * 8, seen=after, since=CHANGED + DAY, changed=["title"])
    test = start(owner, site, pages=[str(pages[0].id)])
    found = result(owner, site, test)
    used = {s["page"]["id"] for s in found["similar"]}
    assert used == {str(pages[n].id) for n in (1, 3, 5, 6, 7, 8)}
    assert found["unread"] == 4
    assert found["updates"] == ["May update"]
    assert [(c["day"], c["page"]["id"]) for c in found["changes"]] == [
        ((CHANGED + DAY * 8).isoformat(), str(pages[0].id))
    ]
    # Another test of the same page says it was changed then too.
    start(owner, site, name="Again", pages=[str(pages[0].id)], changed=(CHANGED + DAY * 5).isoformat())
    found = result(owner, site, test)
    assert [c["day"] for c in found["changes"]] == [
        (CHANGED + DAY * 5).isoformat(),
        (CHANGED + DAY * 8).isoformat(),
    ]


@pytest.mark.django_db(transaction=True)
def test_pages_that_had_stopped_are_not_compared_with(figured):
    owner, site, pages = figured
    gone = PageDay.objects.filter(address__address=pages[1].address, day__gte=CHANGED - DAY * 14)
    assert gone.delete()[0]
    # And one that began in the weeks compared.
    late = PageDay.objects.filter(address__address=pages[2].address, day__lt=CHANGED - DAY * 5)
    assert late.delete()[0]
    found = result(owner, site, start(owner, site, pages=[str(pages[0].id)]))
    assert {s["page"]["id"] for s in found["similar"]} == {str(p.id) for p in pages[3:]}


@pytest.mark.django_db(transaction=True)
def test_a_page_with_no_past_is_left_out_and_named(figured):
    owner, site, pages = figured
    PageDay.objects.filter(address__address=pages[1].address, day__lt=CHANGED - DAY * 20).delete()
    PageDay.objects.filter(address__address=pages[2].address).delete()
    chosen = [str(p.id) for p in pages[:3]]
    found = result(owner, site, start(owner, site, pages=chosen))
    assert found["state"] in ("up", "down", "none")
    assert {p["id"] for p in found["young"]} == set(chosen[1:])
    assert [p["page"]["id"] for p in found["pages"]] == chosen[:1]
    assert not {p["page"]["id"] for p in found["similar"]} & set(chosen)
    # With nothing older beside it, a new page is told as one.
    alone = result(owner, site, start(owner, site, pages=chosen[1:2], changed=(CHANGED - DAY).isoformat()))
    assert (alone["state"], alone["young"]) == ("short", [])


@pytest.mark.django_db(transaction=True)
def test_a_day_before_any_figures_is_missing_and_not_an_error(figured):
    owner, site, pages = figured
    found = result(owner, site, start(owner, site, pages=[str(pages[0].id)], changed="2001-01-01"))
    assert (found["state"], found["low"]) == ("missing", None)


@pytest.mark.django_db(transaction=True)
def test_nothing_is_said_before_the_end(figured):
    owner, site, pages = figured
    test = start(owner, site, pages=[str(pages[0].id)], weeks=4)
    assert test["over"] is False
    found = result(owner, site, test)
    assert (found["state"], found["low"], found["now"], found["similar"]) == ("early", None, None, [])


@pytest.mark.django_db(transaction=True)
def test_a_site_with_no_figures_says_so(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    page = str(by_path("/au/flights").id)
    test = start(client, site["id"], pages=[page])
    found = result(client, site["id"], test)
    assert (found["state"], found["now"], found["pages"]) == ("missing", None, [])


@pytest.mark.django_db(transaction=True)
def test_a_test_follows_its_page_and_is_marked_on_charts(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    flights, cars = by_path("/au/flights"), by_path("/au/cars")
    test = start(client, site["id"], pages=[str(flights.id)], changed="2026-11-12")
    [mark] = marks(client, site, page=str(flights.id))
    assert (mark["kind"], mark["title"], mark["start"], mark["id"]) == (
        "test",
        "New titles",
        "2026-11-12",
        test["id"],
    )
    assert marks(client, site, page=str(cars.id)) == []
    PageUrl.objects.filter(page=flights).update(page=cars)
    [row] = client.get(f"/api/sites/{site['id']}/seo-tests").json()["rows"]
    assert [p["id"] for p in row["pages"]] == [str(cars.id)]
    assert changes(client, site)["kinds"]["test"] == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize(
    "wrong", [{"name": " "}, {"weeks": 3}, {"pages": []}, {"changed": None}, {"name": "a\x00b"}]
)
def test_a_test_that_makes_no_sense_is_refused(fixture_site, wrong):  # noqa: F811
    client, site, _, _ = fixture_site
    start(client, site["id"], 400, **{"pages": [str(by_path("/au/flights").id)]} | wrong)
    assert not SeoTest.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_who_sees_and_starts(fixture_site, place):  # noqa: F811
    client, site, _, _ = fixture_site
    page = str(by_path("/au/flights").id)
    test = start(client, site["id"], pages=[page])
    mel = _login("mel@example.com")
    # A member may start one and see that there is one, and what it found is for owners and admins.
    start(mel, site["id"], pages=[str(by_path("/au/cars").id)], name="Mine")
    # One test for each day a page changed, whatever its length.
    start(mel, site["id"], 409, pages=[page], name="Longer", weeks=8)
    assert mel.get(f"/api/sites/{site['id']}/seo-tests").json()["total"] == 2
    assert mel.get(f"/api/sites/{site['id']}/seo-tests/{test['id']}").status_code == 403
    assert send(mel, "delete", f"/api/sites/{site['id']}/seo-tests/{test['id']}").status_code == 204
    assert client.get(f"/api/sites/{site['id']}/seo-tests/{test['id']}").status_code == 404
    assert SeoTestPage.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_an_update_from_here_can_be_tested_once(post):  # noqa: F811
    client, site, make = post
    brief = make(
        ("create", "publish", at(2), {"sent": {"score": 40.0, "revision": 1}}),
        ("update", "publish", at(9), {"sent": {"score": 71.5, "revision": 4}}),
    )
    offer = client.get(f"/api/briefs/{brief.id}/seo-test-offer").json()
    assert (offer["day"], offer["site"]) == ("2026-11-09", site["id"])
    assert offer["page"]["id"] == str(by_path("/au/flights").id)
    test = start(client, site["id"], send=offer["send"], changed=None)
    assert (test["changed"], test["revision"], test["score_before"], test["score"]) == (
        "2026-11-09",
        4,
        40.0,
        71.5,
    )
    assert test["brief"] == str(brief.id) and [p["id"] for p in test["pages"]] == [offer["page"]["id"]]
    assert client.get(f"/api/briefs/{brief.id}/seo-test-offer").json() is None
    start(client, site["id"], 409, send=offer["send"], changed=None)
    # Those who only read see no more of the send than in its brief's history.
    seen = _login("vic@example.com").get(f"/api/sites/{site['id']}/seo-tests").json()["rows"][0]
    assert (seen["score"], seen["score_before"], seen["revision"]) == (None, None, None)
    assert seen["brief"] == str(brief.id)
    # The first time a page is published there is nothing before it to compare with.
    new = make(("create", "publish", at(3), {"post_id": 8}))
    assert client.get(f"/api/briefs/{new.id}/seo-test-offer").json() is None


@pytest.mark.django_db(transaction=True)
def test_the_score_before_is_of_the_page_as_it_was_imported(post):  # noqa: F811
    client, site, make = post
    brief = make(("update", "publish", at(9)))
    offer = client.get(f"/api/briefs/{brief.id}/seo-test-offer").json()
    DraftVersion.objects.create(
        workspace=brief.workspace,
        brief=brief,
        revision=1,
        last_revision=1,
        created=at(8),
        size=1,
        doc={},
        featured_mode="",
        social_mode="",
        score=33.0,
        labels=[{"what": DraftVersion.Label.IMPORTED}],
    )
    # Imported again since: what it says now isn't what was there before.
    DraftVersion.objects.create(
        workspace=brief.workspace,
        brief=brief,
        revision=2,
        last_revision=2,
        created=at(12),
        size=1,
        doc={},
        featured_mode="",
        social_mode="",
        score=71.0,
        labels=[{"what": DraftVersion.Label.IMPORTED}],
    )
    test = start(client, site["id"], send=offer["send"], changed=None)
    assert test["score_before"] == 33.0


@pytest.mark.django_db(transaction=True)
def test_the_score_before_is_of_the_last_send_readers_saw(post):  # noqa: F811
    client, site, make = post
    brief = make(
        (
            "create",
            "future",
            at(2),
            {"sent": {"score": 40.0}, "post_due": at(4), "post_address": "https://example.com/au/flights"},
        ),
        ("update", "publish", at(9), {"sent": {"score": 71.5}, "post_was": "publish"}),
    )
    offer = client.get(f"/api/briefs/{brief.id}/seo-test-offer").json()
    assert start(client, site["id"], send=offer["send"], changed=None)["score_before"] == 40.0
    # Two on one day are one change: what was there in the weeks before is the score before.
    twice = make(
        ("create", "publish", at(2), {"post_id": 9, "sent": {"score": 40.0}}),
        ("update", "publish", at(12, 17), {"post_id": 9, "sent": {"score": 71.0}}),
        ("update", "publish", at(12, 20), {"post_id": 9, "sent": {"score": 72.0}}),
    )
    offer = client.get(f"/api/briefs/{twice.id}/seo-test-offer").json()
    test = start(client, site["id"], send=offer["send"], changed=None)
    assert (test["score_before"], test["score"]) == (40.0, 72.0)
    # One sent without a score replaced it, so it isn't known.
    blank = make(
        ("create", "publish", at(1), {"post_id": 8, "sent": {"score": 40.0}}),
        ("update", "publish", at(3), {"post_id": 8, "sent": {}}),
        ("update", "publish", at(15), {"post_id": 8, "sent": {"score": 71.5}}),
    )
    offer = client.get(f"/api/briefs/{blank.id}/seo-test-offer").json()
    assert start(client, site["id"], send=offer["send"], changed=None)["score_before"] is None


@pytest.mark.django_db(transaction=True)
def test_a_scheduled_send_counts_from_when_readers_saw_it(post):  # noqa: F811
    client, site, make = post
    there = {"post_address": "https://example.com/au/flights"}
    # Sent on Monday to go live on Tuesday, and updated on Tuesday: nothing was there before Tuesday.
    brief = make(
        ("create", "future", at(2), {"sent": {"score": 40.0}, "post_due": at(3, 17), **there}),
        ("update", "publish", at(3), {"sent": {"score": 72.0}, "post_was": "publish"}),
    )
    offer = client.get(f"/api/briefs/{brief.id}/seo-test-offer").json()
    assert start(client, site["id"], send=offer["send"], changed=None)["score_before"] is None
    # One sent again before its time was never seen, so what was there is the one before it.
    again = make(
        ("create", "publish", at(2), {"post_id": 9, "sent": {"score": 30.0}}),
        ("update", "future", at(4), {"post_id": 9, "sent": {"score": 50.0}, "post_due": at(9), **there}),
        ("update", "publish", at(6), {"post_id": 9, "sent": {"score": 72.0}, "post_was": "publish"}),
    )
    offer = client.get(f"/api/briefs/{again.id}/seo-test-offer").json()
    assert start(client, site["id"], send=offer["send"], changed=None)["score_before"] == 30.0


@pytest.mark.django_db(transaction=True)
def test_only_the_latest_send_of_a_known_page_is_offered(post):  # noqa: F811
    client, site, make = post
    # Published as a new post since, which has no before.
    brief = make(("create", "publish", at(2)), ("update", "publish", at(9)))
    PublishAttempt.objects.filter(publication__brief=brief, action="update").update(action="create")
    assert client.get(f"/api/briefs/{brief.id}/seo-test-offer").json() is None
    known = make(("create", "publish", at(2)), ("update", "publish", at(9)))
    assert client.get(f"/api/briefs/{known.id}/seo-test-offer").json()["day"] == "2026-11-09"
    # A copy elsewhere was updated since, so that is what was just sent, and it can't be tested here.
    last = PublishAttempt.objects.get(publication__brief=known, action="update")
    last.pk, last.finished, last.post_link = None, at(12), "https://staging.example.org/au/flights"
    last.save(force_insert=True)
    assert client.get(f"/api/briefs/{known.id}/seo-test-offer").json() is None
    last.delete()
    offer = client.get(f"/api/briefs/{known.id}/seo-test-offer").json()
    PageUrl.objects.filter(page=by_path("/au/flights")).delete()
    assert client.get(f"/api/briefs/{known.id}/seo-test-offer").json() is None
    start(client, site["id"], 400, send=offer["send"], changed=None)


@pytest.mark.django_db(transaction=True)
def test_a_site_deleted_takes_its_tests(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    start(client, site["id"], pages=[str(by_path("/au/flights").id)])
    assert send(client, "delete", f"/api/sites/{site['id']}").status_code in (200, 204)
    assert not SeoTest.objects.exists() and not SeoTestPage.objects.exists()
