"""What needs attention: docs/decisions/0222. Every address and number is made up."""

from datetime import date, datetime, time

import pytest
from django.utils import timezone

from accounts.models import Workspace
from googledata import query
from googledata.models import Property, SiteProperty
from googledata.properties import GOOGLE_ZONE, google_today
from portfolio import attention, counting
from portfolio.models import CountedDay, SiteCount

from .helpers import send
from .test_all_sites import DAY, counted, google, row  # noqa: F401 - `google` is a fixture
from .test_search_console import D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

LAST = google_today() - DAY * 5


def n(clicks: int, impressions: int) -> dict:
    return {"clicks": clicks, "impressions": impressions}


def test_the_rule():
    assert attention.fell(100, 70) and not attention.fell(100, 71)
    # A fifth of a big site, and more than that of a small one.
    assert not attention.fell(1000, 801) and attention.fell(1000, 800)
    assert not attention.fell(35, 6)
    assert attention.season(99, 1) is None and attention.season(None, 1) is None
    assert attention.season(200, 100) == 0.5
    assert attention.season(200, 400) == 1
    assert attention.cause(n(100, 1000), n(50, 500)) == "shown"
    assert attention.cause(n(100, 1000), n(50, 1200)) == "clicked"
    assert attention.cause(n(100, 1000), n(50, 750)) == "both"
    assert attention.cause(n(100, 1000), n(0, 0)) == "shown"


def made(name: str, *daily: tuple[date, date, int], last: date = LAST, asked: date | None = None) -> str:
    """A site with these clicks a day already counted, from one day to another."""
    from sites.models import Site

    workspace = Workspace.objects.earliest("created")
    site = Site.objects.create(workspace=workspace, name=name, home=f"https://{name}.example/")
    own = Property.objects.create(workspace=workspace, site_url=site.home, level="siteOwner")
    reach = asked or last
    own.imported_at = datetime.combine(reach + DAY * 5, time(12), GOOGLE_ZONE)
    own.save()
    SiteProperty.objects.create(workspace=workspace, site=site, property=own)
    first = min(start for start, _end, _clicks in daily)
    clicks = {first + DAY * k: 0 for k in range((reach - first).days + 1)}
    for start, end, each in daily:
        clicks |= {start + DAY * k: each for k in range((end - start).days + 1)}
    CountedDay.objects.bulk_create(
        CountedDay(
            workspace=workspace,
            site=site,
            day=day,
            clicks=c,
            impressions=c * 20,
            placed=c * 20,
            weighted=c * 100,
            held=day <= last,
            fits=True,
            known=True,
            whole=True,
        )
        for day, c in clicks.items()
    )
    SiteCount.objects.create(
        workspace=workspace,
        site=site,
        shape=counting.shapes(workspace)[site.id],
        counted=timezone.now() + DAY,
        first=first,
        last=last,
        reach=reach,
    )
    return str(site.id)


def month(end: date, clicks: int) -> tuple[date, date, int]:
    return end - DAY * 27, end, clicks


def look(client, **asked) -> dict:
    said = client.get("/api/all-sites/attention", asked)
    assert said.status_code == 200, said.content
    return said.json()


def ids(said: dict) -> list[str]:
    return [f["site_id"] for f in said["falls"]]


BEFORE, YEAR = LAST - DAY * 28, LAST - query.YEAR


def test_the_most_lost_beyond_the_season_comes_first(owner):
    big = made("big", month(BEFORE, 100), month(LAST, 60))
    small = made("small", month(BEFORE, 10), month(LAST, 1))
    made("tiny", month(BEFORE, 1), month(LAST, 0))
    made("steady", month(BEFORE, 100), month(LAST, 85))
    # Halves every year at this time.
    yearly = made("yearly", month(YEAR - DAY * 28, 80), month(YEAR, 40), month(BEFORE, 200), month(LAST, 98))
    # Falls a fifth every year, and this time by more.
    more = made("more", month(YEAR - DAY * 28, 50), month(YEAR, 40), month(BEFORE, 100), month(LAST, 40))
    # Last year it grew, which promises nothing.
    grew = made("grew", month(YEAR - DAY * 28, 40), month(YEAR, 80), month(BEFORE, 50), month(LAST, 30))
    said = look(owner)
    assert ids(said) == [big, more, grew, small] or ids(said) == [more, big, grew, small]
    assert said["seasonal"] == [yearly]
    falls = {f["site_id"]: f for f in said["falls"]}
    assert (falls[big]["lost"], falls[big]["beyond"], falls[big]["last_year"]) == (1120, 1120, None)
    assert (falls[more]["lost"], falls[more]["beyond"], falls[more]["last_year"]) == (1680, 1120, 20)
    assert falls[grew]["last_year"] == 0
    assert falls[big]["cause"] == "shown"
    assert falls[big]["period"] == {"start": str(LAST - DAY * 27), "end": str(LAST)}
    assert falls[big]["against"] == {"start": str(LAST - DAY * 55), "end": str(BEFORE)}
    # Hidden by this person, so not shown to them.
    send(owner, "put", f"/api/all-sites/{big}/choice", {"pinned": False, "hidden": True})
    assert big not in ids(look(owner))
    group = send(owner, "post", "/api/site-groups", {"name": "Two", "sites": [big, small]}).json()
    assert ids(look(owner, group=group["id"])) == [big, small]
    assert owner.get("/api/all-sites/attention", {"group": big}).status_code == 404


def test_each_site_is_judged_up_to_its_own_last_day(owner):
    # Google is two days later with this one.
    behind = LAST - DAY * 2
    late = made("late", month(behind - DAY * 28, 100), month(behind, 50), last=behind)
    # No clicks at all for a month, and asked about all the same.
    gone = made("gone", month(BEFORE, 40), last=BEFORE, asked=LAST)
    made("current", month(BEFORE, 10), month(LAST, 10))
    # Nothing known for weeks: that is not a fall.
    made("stopped", month(BEFORE, 100), last=BEFORE)
    # Half of the dates compared with.
    made("new", (LAST - DAY * 40, BEFORE, 100), month(LAST, 10))
    said = look(owner)
    assert ids(said) == [late, gone]
    assert said["falls"][0]["period"]["end"] == str(behind)
    assert said["falls"][1]["now"]["clicks"] == 0


def test_a_site_that_stopped_long_ago_is_no_fall_even_alone(owner):
    end = LAST - DAY * 90
    made("old", month(end - DAY * 28, 100), month(end, 50), last=end)
    assert look(owner)["falls"] == []


def test_days_google_cut_short_are_no_fall(owner):
    made("cut", month(BEFORE, 100), month(LAST, 60))
    CountedDay.objects.filter(day__gt=BEFORE).update(whole=False)
    assert look(owner)["falls"] == []
    # Cut short all the time, as a very big site is, it is compared like for like.
    CountedDay.objects.update(whole=False)
    assert len(look(owner)["falls"]) == 1


def test_days_google_cut_short_last_year_are_no_season(owner):
    made("yearly", month(YEAR - DAY * 28, 100), month(YEAR, 45), month(BEFORE, 100), month(LAST, 50))
    assert len(look(owner)["seasonal"]) == 1
    CountedDay.objects.filter(day__gt=YEAR - DAY * 28, day__lte=YEAR).update(whole=False)
    said = look(owner)
    assert (said["seasonal"], [f["last_year"] for f in said["falls"]]) == ([], [None])


def test_the_page_that_lost_most_is_named(owner, google):  # noqa: F811
    def day(k: int) -> list:
        early = k >= 28
        return [row(f"{WWW}a", 40 if early else 5, 900, 2.0), row(f"{WWW}b", 9 if early else 5, 900, 2.0)]

    # Few days with figures, as each takes a while to import. The others were quiet.
    google.add(WWW, {D3 - DAY * k: day(k) for k in (0, 1, 2, 30, 31, 55)})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site, 3)
    counted(owner)
    [fall] = look(owner)["falls"]
    assert (fall["lost"], fall["cause"], fall["now"]["clicks"]) == (3 * 39, "clicked", 3 * 10)
    assert (fall["page"]["address"], fall["page"]["clicks"]) == (f"{WWW}a", 3 * 35)
    # None is when Google left pages out of more of these days than of those before.
    CountedDay.objects.filter(property=None, day=D3).update(whole=False)
    assert look(owner)["falls"][0]["page"] is None
    CountedDay.objects.filter(property=None).update(whole=True)
    # With the pages of a day still to come, no page is blamed for it.
    CountedDay.objects.filter(property=None, day=D3).update(known=False)
    [fall] = look(owner)["falls"]
    assert (fall["lost"], fall["page"]) == (3 * 39, None)


def test_sites_held_up_by_the_same_thing_are_one_line(owner, monkeypatch):
    one, two = made("one", month(LAST, 5)), made("two", month(LAST, 5))
    three = made("three", month(LAST, 5))
    alike = {one: "Connect it again.", two: "Connect it again.", three: "Google refused it."}

    def warnings(_workspace, found):
        site_of = dict(SiteProperty.objects.values_list("property", "site"))
        return {p.id: alike[str(site_of[p.id])] for p in found}

    monkeypatch.setattr("portfolio.reading.upkeep.warnings", warnings)
    said = look(owner)["problems"]
    assert [(p["said"], set(p["sites"])) for p in said] == [
        ("Connect it again.", {one, two}),
        ("Google refused it.", {three}),
    ]


def test_only_owners_and_admins_are_told(place):  # noqa: F811
    made("big", month(BEFORE, 100), month(LAST, 60))
    assert len(look(place["owner"])["falls"]) == 1
    nothing = {"problems": [], "falls": [], "seasonal": []}
    assert look(_login("mel@example.com")) == nothing
    assert _login("gus@example.com").get("/api/all-sites/attention").status_code == 403
