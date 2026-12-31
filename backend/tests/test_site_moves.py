"""A site that moved, and which of its pages came across: docs/decisions/0224. Every address and
number is made up."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from accounts.models import Workspace
from portfolio.models import SiteMove
from portfolio.moves import periods
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_all_sites import DAY, OTHER, counted, get, google, row  # noqa: F401 - `google` is a fixture
from .test_search_console import D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture

pytestmark = pytest.mark.django_db(transaction=True)

MOVED = D3 - DAY * 2


def test_the_newest_days_are_beside_the_same_weekdays_before_the_move():
    moved = date(2026, 9, 16)
    for since in (1, 6, 7, 8, 28, 90):
        last = moved + timedelta(days=since - 1)
        now, before = periods(moved, last)
        assert now == (last - timedelta(days=min(28, since) - 1), last)
        assert (before[1] - before[0], before[1].weekday()) == (now[1] - now[0], last.weekday())
        assert moved - timedelta(days=7) <= before[1] < moved
    # Not yet moved, or no figures since.
    assert periods(moved, moved - DAY) == (None, (moved - DAY * 28, moved - DAY))


def page(site: str, address: str, redirects_to: str = "") -> Page:
    workspace, now = Workspace.objects.earliest("created"), timezone.now()
    made = Page.objects.create(
        workspace=workspace,
        address=address,
        first_seen=now,
        last_seen=now,
        read_at=now if redirects_to else None,
        mark="redirected" if redirects_to else "",
        final_address=redirects_to,
    )
    SitePage.objects.create(workspace=workspace, site_id=site, page=made)
    host, _, path = address.removeprefix("https://").partition("/")
    PageUrl.objects.create(workspace=workspace, page=made, key=f"{host}/{path}", host=host, path=f"/{path}")
    return made


def move(client, old: str, new: str, day: date = MOVED, status: int = 201) -> dict:
    said = send(client, "post", "/api/site-moves", {"old": old, "new": new, "moved_on": str(day)})
    assert said.status_code == status, said.content
    return said.json()


def look(client, made: dict, status: int = 200, **asked) -> dict:
    said = client.get(f"/api/site-moves/{made['id']}", asked)
    assert said.status_code == status, said.content
    return said.json()


def test_how_a_move_went_and_what_is_not_across(owner, google):  # noqa: F811
    was = [
        row(f"{WWW}", 10, 100, 2.0),
        row(f"{WWW}about", 5, 50, 2.0),
        row(f"{WWW}about?ref=mail", 1, 10, 2.0),
        row(f"{WWW}pricing/", 4, 40, 2.0),
        row(f"{WWW}team", 3, 30, 2.0),
        row(f"{WWW}lost", 7, 70, 2.0),
        row(f"{WWW}folded", 6, 60, 2.0),
    ]
    since = [row(f"{OTHER}", 8, 100, 2.0), row(f"{OTHER}about-us", 4, 50, 2.0)]
    google.add(WWW, {D3 - DAY * n: was if n > 2 else [row(f"{WWW}about", 1, 9, 2.0)] for n in range(10)})
    google.add(OTHER, {D3 - DAY * n: since for n in range(3)})
    old, new = site_for(owner), site_for(owner, OTHER, name="New")
    for site, property_ in ((old, WWW), (new, OTHER)):
        use(owner, site, property_)
        fetch(owner, site)
    page(old, f"{WWW}about", f"{OTHER}about-us")
    page(old, f"{WWW}about?ref=mail", f"{OTHER}about-us")
    page(old, f"{WWW}folded", OTHER)
    page(old, f"{WWW}lost")
    page(new, f"{OTHER}pricing")
    made = move(owner, old, new)
    said = counted(owner)["moves"]
    assert said == [{"id": made["id"], "old": old, "new": new, "moved_on": str(MOVED)}]

    said = look(owner, made, show="all")
    assert (said["now"], said["before"]) == (
        {"start": str(MOVED), "end": str(D3)},
        {"start": str(MOVED - DAY * 7), "end": str(D3 - DAY * 7)},
    )
    assert (said["clicks_before"], said["clicks_old"], said["clicks_new"]) == (36 * 3, 3, 36)
    pages = {p["old"][0]: p for p in said["pages"]}
    how = {address: (p["to"], p["by"], p["state"]) for address, p in pages.items()}
    assert how == {
        WWW: (OTHER, "address", "across"),
        f"{WWW}about": (f"{OTHER}about-us", "redirect", "across"),
        # The same address but for the slash, and Google hasn't shown it.
        f"{WWW}pricing/": (f"{OTHER}pricing", "address", "unseen"),
        f"{WWW}team": (None, "", "missing"),
        f"{WWW}lost": (None, "", "missing"),
        f"{WWW}folded": (OTHER, "redirect", "home"),
    }
    # Two old addresses of one new page are one row, so its clicks are counted once.
    about = pages[f"{WWW}about"]
    assert about["old"] == [f"{WWW}about", f"{WWW}about?ref=mail"]
    assert (about["before"], about["now_old"], about["now_new"]) == (18, 3, 12)
    # The clicks of the new home page are for the old one.
    assert (pages[f"{WWW}folded"]["now_new"], pages[WWW]["now_new"]) == (None, 24)
    assert said["counts"] == {"across": 3, "unseen": 1, "missing": 2, "home": 1}
    assert (said["clicks"]["missing"], said["unread"]) == (30, 2)
    # What is left, most clicks lost first.
    left = look(owner, made)
    assert [p["old"][0].removeprefix(WWW) for p in left["pages"]] == ["lost", "folded", "pricing/", "team"]
    assert [(p["old"], p["new"], p["total"]) for p in said["points"]] == [(36, None, 36)] * 7 + [
        (1, 12, 13)
    ] * 3
    assert not any(p["part"] for p in said["points"])


def test_keeping_a_move(owner):
    old, new = site_for(owner), site_for(owner, OTHER, name="New")
    folder = site_for(owner, f"{WWW}au/", name="Folder")
    made = move(owner, old, new)
    # Said again, only the day changes.
    assert move(owner, old, new, MOVED - DAY)["id"] == made["id"]
    assert SiteMove.objects.get().moved_on == MOVED - DAY
    move(owner, old, old, status=400)
    move(owner, new, old, status=400)
    move(owner, old, new, timezone.now().date() + DAY * 3, status=400)
    assert "share pages" in move(owner, old, folder, status=400)["detail"]
    path = f"/api/site-moves/{made['id']}"
    assert send(owner, "put", path, {"moved_on": str(MOVED)}).json()["moved_on"] == str(MOVED)
    # Nothing imported yet: that is said, and nothing is counted.
    said = look(owner, made)
    assert (said["waiting"], said["now"], said["points"], said["pages"]) == ([old, new], None, [], [])
    assert send(owner, "delete", path).status_code == 204
    assert send(owner, "delete", path).status_code == 404
    look(owner, made, 404)
    # It goes with either of its sites.
    move(owner, old, new)
    assert send(owner, "delete", f"/api/sites/{new}").status_code == 204
    assert (SiteMove.objects.count(), Site.objects.filter(id=old).count()) == (0, 1)
    assert get(owner)["moves"] == []


def test_before_there_are_figures_from_the_new_site(owner, google):  # noqa: F811
    google.add(WWW, {D3 - DAY * n: [row(f"{WWW}a", 2, 20, 2.0)] for n in range(3)})
    old, new = site_for(owner), site_for(owner, OTHER, name="New")
    use(owner, old, WWW)
    fetch(owner, old)
    counted(owner)
    # It moved after the last day held.
    said = look(owner, move(owner, old, new, D3 + DAY), show="all")
    assert (said["waiting"], said["now"], said["clicks_before"], said["clicks_new"]) == ([new], None, 6, None)
    assert [(p["state"], p["now_old"]) for p in said["pages"]] == [("missing", None)]
