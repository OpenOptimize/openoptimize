"""A site that moved, and which of its pages came across: docs/decisions/0224. Every address and
number is made up."""

import hashlib
from datetime import date, timedelta

import httpx
import pytest
from django.utils import timezone

from accounts.models import Workspace
from googledata.models import PageDay, Property, SearchAddress, SearchDay, SiteProperty
from portfolio import counting
from portfolio.models import CountedDay, SiteMove
from portfolio.moves import periods
from sites import addresses
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_all_sites import DAY, OTHER, count, counted, get, google, row  # noqa: F401 - `google` is a fixture
from .test_search_console import D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_site_index import HTML, by_path, fixture_site, read  # noqa: F401 - `fixture_site` is a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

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


THIRD = "https://third.example/"


def feed(site: str, home: str, days: dict, asked: bool = True) -> Property:
    """A site's page figures, as {day: {address: clicks}}, written as an import would leave them.
    Without `asked` the days it has none for are unknown, not quiet."""
    workspace, now = Workspace.objects.earliest("created"), timezone.now() - timedelta(hours=1)
    far = D3 - DAY * 480 if asked else None
    given = Property.objects.create(
        workspace=workspace, site_url=home, level="workspace", status="done", stage="rest",
        since=D3 - DAY * 480, looked_since=far, unbroken_since=far, final_until=D3,
        imported_at=now if asked else None,
    )  # fmt: skip
    SiteProperty.objects.create(workspace=workspace, site_id=site, property=given)
    ids = {}
    for address in sorted({address for own in days.values() for address in own}):
        key, host, path = addresses.page_key(addresses.page_address(address))
        digest = hashlib.sha256(address.encode()).hexdigest()
        ids[address] = SearchAddress.objects.create(
            workspace=workspace, property=given, digest=digest, address=address, key=key, host=host, path=path
        ).id
    SearchDay.objects.bulk_create(
        SearchDay(workspace=workspace, property=given, day=day, imported=now, by_page=True) for day in days
    )
    PageDay.objects.bulk_create(
        PageDay(
            workspace=workspace, property=given, address_id=ids[address], day=day, country="",
            clicks=clicks, impressions=clicks * 10, position=2.0,
        )
        for day, own in days.items()
        for address, clicks in own.items()
    )  # fmt: skip
    return given


def tally() -> None:
    counting.nudge(Workspace.objects.earliest("created"))
    count()


def span(days: int, last: date, own: dict) -> dict:
    return {last - DAY * n: own for n in range(days)}


def two(owner) -> tuple[str, str]:
    return site_for(owner, name="Old"), site_for(owner, OTHER, name="New")


def states(said: dict) -> dict:
    return {p["old"][0]: (p["to"], p["by"], p["state"]) for p in said["pages"]}


def test_a_redirect_to_another_domain_is_known_from_reading_the_old_page(fixture_site):  # noqa: F811
    client, site, requests, replies = fixture_site
    replies["/au/cars"] = httpx.Response(301, headers={"location": "https://new.example/car-rental"})
    read(client, site)
    cars = by_path("/au/cars")
    assert (cars.mark, cars.final_address) == ("redirected", "https://new.example/car-rental")
    assert not any("new.example" in str(asked) for asked in requests)
    new = make_site(client, home="https://new.example/", name="New")
    old_page, new_page = "https://example.com/au/cars", "https://new.example/car-rental"
    feed(site["id"], "https://example.com/", span(10, MOVED - DAY, {old_page: 5}))
    feed(new["id"], "https://new.example/", span(3, D3, {new_page: 4}))
    tally()
    said = look(client, move(client, site["id"], new["id"]), show="all")
    assert (states(said), said["unread"]) == ({old_page: (new_page, "redirect", "across")}, 0)


def test_unknown_clicks_are_never_zero(owner):
    old, new = two(owner)
    feed(old, WWW, {**span(10, MOVED - DAY, {f"{WWW}a": 5}), **span(3, D3, {f"{WWW}a": 1})})
    page(new, f"{OTHER}a")
    tally()
    made = move(owner, old, new)
    said = look(owner, made, show="all")
    # The new site has no figures, so nothing is said of its pages.
    assert (said["clicks_old"], said["clicks_new"], said["waiting"]) == (3, None, [new])
    assert [(p["state"], p["now_old"], p["now_new"]) for p in said["pages"]] == [("waiting", 3, None)]
    assert [p["total"] for p in said["points"][-4:]] == [5, None, None, None]


def test_an_old_site_never_asked_about_the_days_since_is_unknown(owner):
    old, new = two(owner)
    feed(old, WWW, span(10, MOVED - DAY * 7, {f"{WWW}a": 5}), asked=False)
    feed(new, OTHER, span(3, D3, {f"{OTHER}a": 4}))
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert (said["clicks_old"], said["clicks_new"], said["partial"]) == (None, 12, True)
    assert [(p["state"], p["now_old"], p["now_new"]) for p in said["pages"]] == [("across", None, 12)]
    assert said["points"][-1]["total"] is None


def test_days_only_one_site_has_yet_are_not_clicks_lost(owner):
    old, new = two(owner)
    feed(old, WWW, {**span(20, D3 - DAY * 10, {f"{WWW}a": 100}), **span(10, D3, {f"{WWW}a": 10})})
    feed(new, OTHER, span(8, D3 - DAY * 2, {f"{OTHER}a": 90}), asked=False)
    tally()
    said = look(owner, move(owner, old, new, D3 - DAY * 9))
    assert said["now"] == {"start": str(D3 - DAY * 9), "end": str(D3 - DAY * 2)}
    now = said["clicks_old"] + said["clicks_new"]
    assert (said["clicks_before"], now, said["partial"]) == (800, 800, False)
    assert {p["total"] for p in said["points"]} == {100}


def test_no_figures_from_before_the_move(owner):
    old, new = two(owner)
    feed(old, WWW, span(2, D3, {f"{WWW}a": 5}))
    feed(new, OTHER, span(3, D3, {f"{OTHER}a": 5}))
    tally()
    said = look(owner, move(owner, old, new), show="all", page=9)
    assert (said["clicks_before"], said["total"], said["page"]) == (None, 0, 1)


def test_the_old_home_page_by_any_of_its_addresses(owner):
    old, new = two(owner)
    was = {WWW: 9, f"{WWW}?from=map": 5, f"{WWW}inner": 4}
    feed(old, WWW, span(10, MOVED - DAY, was))
    feed(new, OTHER, span(3, D3, {OTHER: 9}))
    for address in (f"{WWW}?from=map", f"{WWW}inner"):
        page(old, address, OTHER)
    tally()
    made = move(owner, old, new)
    said = look(owner, made, show="all")
    assert states(said) == {WWW: (OTHER, "redirect", "across"), f"{WWW}inner": (OTHER, "redirect", "home")}
    # A page past the end is the last one, and not an empty list.
    assert look(owner, made, show="all", page=9)["page"] == 1


def test_the_same_path_when_the_home_page_is_in_a_folder(owner):
    def whole(name: str, home: str) -> str:
        host = home.split("/")[2]
        body = {
            "name": name,
            "home": f"{home}en/",
            "markets": [{"country": "US", "language": "en"}],
            "scopes": [{"kind": "include", "host": host, "path": "/"}],
        }
        return send(owner, "post", "/api/sites", body).json()["id"]

    old, new = whole("Old", WWW), whole("New", OTHER)
    paths = ["en/", "en/x", "fr/x", "", "en/slash"]
    feed(old, WWW, span(10, MOVED - DAY, {WWW + path: 3 for path in paths}))
    feed(new, OTHER, span(3, D3, {OTHER + path: 3 for path in [*paths[:4], "en/slash/"]}))
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        **{WWW + path: (OTHER + path, "address", "across") for path in paths[:4]},
        f"{WWW}en/slash": (f"{OTHER}en/slash/", "address", "across"),
    }


def test_redirects_elsewhere_broken_pages_and_failed_reads(owner):
    old, new = two(owner)
    names = ["split", "dead", "led", "alias", "failed", "plain"]
    feed(old, WWW, span(10, MOVED - DAY, {WWW + name: 5 for name in names}))
    feed(new, OTHER, span(3, D3, {f"{OTHER}other": 5}))
    page(old, f"{WWW}split", f"{THIRD}split")
    page(old, f"{WWW}led", f"{OTHER}gone")
    for name in ("dead", "gone"):
        Page.objects.filter(id=page(new, OTHER + name).id).update(mark="not_ok", status_code=404)
    to = page(new, f"{OTHER}now-here")
    host = OTHER.split("/")[2]
    PageUrl.objects.create(
        workspace=to.workspace, page=to, key=f"{host}/alias", host=host, path="/alias", kind="redirect"
    )
    # Where it led before the read that failed still stands, and the page counts as unread.
    Page.objects.filter(id=page(old, f"{WWW}failed", f"{OTHER}kept").id).update(mark="failed")
    Page.objects.filter(id=page(old, f"{WWW}plain").id).update(mark="failed", read_at=timezone.now())
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        f"{WWW}split": (f"{THIRD}split", "redirect", "elsewhere"),
        f"{WWW}dead": (None, "", "missing"),
        f"{WWW}led": (f"{OTHER}gone", "redirect", "broken"),
        f"{WWW}alias": (f"{OTHER}now-here", "address", "unseen"),
        f"{WWW}failed": (f"{OTHER}kept", "redirect", "unseen"),
        f"{WWW}plain": (None, "", "missing"),
    }
    assert said["unread"] == 2


def test_both_dates_are_counted_the_same_way(owner):
    """A property gives other numbers than its pages do, so a steady site would seem to change."""
    old, new = two(owner)
    given = feed(old, WWW, span(20, D3, {f"{WWW}a": 120}))
    feed(new, OTHER, span(3, D3, {f"{OTHER}a": 1}))
    tally()
    CountedDay.objects.filter(site_id=old, property=given).delete()
    CountedDay.objects.bulk_create(
        CountedDay(
            workspace=given.workspace, site_id=old, property=given, day=D3 - DAY * n,
            clicks=100, impressions=1000, fits=n != 0,
        )
        for n in range(20)
    )  # fmt: skip
    said = look(owner, move(owner, old, new))
    assert (said["clicks_before"], said["clicks_old"]) == (360, 360)
    assert {p["old"] for p in said["points"]} == {120}


def test_another_site_that_moved_to_the_same_one_is_named(owner):
    old, new = two(owner)
    third = site_for(owner, THIRD, name="Third")
    made = move(owner, old, new)
    move(owner, third, new)
    assert look(owner, made)["also"] == [third]
    # And from the other side, a site split into two says where the rest of its clicks went.
    split = move(owner, old, third)
    assert (look(owner, made)["split"], look(owner, split)["split"]) == ([third], [new])


def test_a_redirect_by_way_of_the_domain_without_www(owner):
    old, new = two(owner)
    feed(old, WWW, {**span(10, MOVED - DAY, {f"{WWW}a": 5, f"{WWW}b": 4}), **span(3, D3, {f"{WWW}left": 1})})
    host = OTHER.split("/")[2]
    twin = host.removeprefix("www.") if host.startswith("www.") else f"www.{host}"
    feed(new, OTHER, span(3, D3, {f"{OTHER}a": 5}))
    page(old, f"{WWW}a", f"https://{twin}/a")
    page(old, f"{WWW}b", f"https://{twin}/")
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        f"{WWW}a": (f"{OTHER}a", "redirect", "across"),
        f"{WWW}b": (OTHER, "redirect", "home"),
    }
    assert next(p for p in said["pages"] if p["state"] == "across")["now_new"] == 15


def test_a_file_opens_and_an_old_read_says_too_little(owner):
    old, new = two(owner)
    feed(old, WWW, span(10, MOVED - DAY, {f"{WWW}list": 5, f"{WWW}before": 4}))
    feed(new, OTHER, span(3, D3, {f"{OTHER}other": 5}))
    page(old, f"{WWW}list", f"{OTHER}list.pdf")
    Page.objects.filter(id=page(new, f"{OTHER}list.pdf").id).update(mark="not_ok", status_code=200)
    # As a version that didn't keep where it leads left it.
    Page.objects.filter(id=page(old, f"{WWW}before").id).update(mark="redirected", read_at=timezone.now())
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        f"{WWW}list": (f"{OTHER}list.pdf", "redirect", "unseen"),
        f"{WWW}before": (None, "", "missing"),
    }
    assert said["unread"] == 1


def test_the_old_home_page_when_the_redirect_keeps_what_follows_it(owner):
    old, new = two(owner)
    was = {WWW: 50, f"{WWW}?from=map": 20, f"{WWW}?from=mail": 9, f"{WWW}?from=ad": 3}
    feed(old, WWW, {**span(10, MOVED - DAY, was), **span(3, D3, {f"{WWW}left": 1})})
    # Google shows one of them at the new address, so that one has a row of its own.
    feed(new, OTHER, span(3, D3, {OTHER: 70, f"{OTHER}?from=ad": 3}))
    for tail in ("?from=map", "?from=ad"):
        page(old, WWW + tail, OTHER + tail)
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        WWW: (OTHER, "redirect", "across"),
        f"{WWW}?from=ad": (f"{OTHER}?from=ad", "redirect", "across"),
    }
    [home] = [p for p in said["pages"] if p["old"][0] == WWW]
    assert (home["before"], home["now_new"], len(home["old"])) == (237, 210, 3)


def test_an_inner_page_sent_to_the_root_above_the_new_home_page(owner):
    old = site_for(owner, name="Old")
    body = {
        "name": "New",
        "home": f"{OTHER}en/",
        "markets": [{"country": "US", "language": "en"}],
        "scopes": [{"kind": "include", "host": OTHER.split("/")[2], "path": "/"}],
    }
    new = send(owner, "post", "/api/sites", body).json()["id"]
    feed(old, WWW, span(10, MOVED - DAY, {f"{WWW}x": 5, f"{WWW}y": 4}))
    feed(new, OTHER, span(3, D3, {f"{OTHER}en/": 8, OTHER: 3}))
    page(old, f"{WWW}x", OTHER)
    page(old, f"{WWW}y", THIRD)
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        f"{WWW}x": (OTHER, "redirect", "home"),
        f"{WWW}y": (THIRD, "redirect", "elsewhere"),
    }


def test_a_page_named_after_the_question_mark_is_not_the_home_page(owner):
    old, new = two(owner)
    was = {WWW: 10, f"{WWW}?p=12": 8, f"{WWW}?p=13": 6, f"{WWW}?p=14": 5, f"{WWW}?utm_source=x": 2}
    feed(old, WWW, {**span(10, MOVED - DAY, was), **span(3, D3, {f"{WWW}left": 1})})
    feed(new, OTHER, span(3, D3, {OTHER: 9, f"{OTHER}?p=14": 5}))
    page(old, f"{WWW}?p=13", OTHER)
    page(old, f"{WWW}?p=14", f"{OTHER}?p=14")
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        WWW: (OTHER, "address", "across"),
        f"{WWW}?p=12": (None, "", "missing"),
        f"{WWW}?p=13": (OTHER, "redirect", "home"),
        f"{WWW}?p=14": (f"{OTHER}?p=14", "redirect", "across"),
    }
    assert said["unread"] == 1


@pytest.mark.parametrize("shown", [False, True])
def test_homepage_redirect_keeps_the_destination_page_query(owner, shown):
    old, new = two(owner)
    target = f"{OTHER}?p=14"
    feed(old, WWW, {**span(10, MOVED - DAY, {WWW: 9}), **span(3, D3, {f"{WWW}left": 1})})
    visits = {OTHER: 8}
    if shown:
        visits[target] = 2
    feed(new, OTHER, span(3, D3, visits))
    page(old, WWW, target)
    page(new, target)
    tally()

    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {WWW: (target, "redirect", "across" if shown else "unseen")}
    [matched] = said["pages"]
    assert matched["now_new"] == (6 if shown else 0)


def test_a_page_someone_joined_by_hand_is_not_said_to_redirect(owner):
    old, new = two(owner)
    feed(old, WWW, {**span(10, MOVED - DAY, {f"{WWW}a": 9}), **span(3, D3, {f"{WWW}left": 1})})
    feed(new, OTHER, span(3, D3, {f"{OTHER}b": 2}))
    page(old, f"{WWW}a")
    page(new, f"{OTHER}b")
    asked = {"moves": [{"old": f"{WWW}a", "new": f"{OTHER}b"}]}
    said = send(owner, "post", f"/api/sites/{new}/moves", asked)
    assert said.json()["joined"] == 1, said.content
    tally()
    assert states(look(owner, move(owner, old, new), show="all")) == {
        f"{WWW}a": (f"{OTHER}b", "person", "across")
    }


def test_what_was_joined_by_hand_is_said_beside_a_redirect_and_for_its_other_addresses(owner):
    old, new = two(owner)
    was = {f"{WWW}a": 9, f"{WWW}a-before": 7, f"{WWW}c": 20}
    feed(old, WWW, {**span(10, MOVED - DAY, was), **span(3, D3, {f"{WWW}left": 1})})
    feed(new, OTHER, span(3, D3, {f"{OTHER}b": 2}))
    first = page(old, f"{WWW}a")
    key, host, path = addresses.page_key(f"{WWW}a-before")
    PageUrl.objects.create(
        workspace=first.workspace, page=first, key=key, host=host, path=path, kind=PageUrl.Kind.REDIRECT
    )
    page(new, f"{OTHER}b")
    asked = {"moves": [{"old": f"{WWW}a", "new": f"{OTHER}b"}]}
    assert send(owner, "post", f"/api/sites/{new}/moves", asked).json()["joined"] == 1
    tally()
    moved = move(owner, old, new)
    [row] = look(owner, moved, show="all")["pages"][1:]
    assert (len(row["old"]), row["by"]) == (2, "person")
    # Another old page has a redirect to it, which says nothing of these two.
    page(old, f"{WWW}c", f"{OTHER}b")
    [row] = look(owner, moved, show="all")["pages"]
    assert (len(row["old"]), row["by"]) == (3, "person")


@pytest.mark.parametrize("covers", ["/", "/en/"])
def test_the_old_home_page_sent_to_the_root_above_the_new_one(owner, covers):
    old = site_for(owner, name="Old")
    body = {
        "name": "New",
        "home": f"{OTHER}en/",
        "markets": [{"country": "US", "language": "en"}],
        "scopes": [{"kind": "include", "host": OTHER.split("/")[2], "path": covers}],
    }
    new = send(owner, "post", "/api/sites", body).json()["id"]
    feed(old, WWW, {**span(10, MOVED - DAY, {WWW: 9, f"{WWW}x": 5}), **span(3, D3, {f"{WWW}left": 1})})
    feed(new, OTHER, span(3, D3, {f"{OTHER}en/": 8}))
    page(old, WWW, OTHER)
    page(old, f"{WWW}x", OTHER)
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        WWW: (f"{OTHER}en/", "redirect", "across"),
        f"{WWW}x": (OTHER, "redirect", "home"),
    }


def test_an_inner_page_sent_to_a_home_page_that_leads_on(owner):
    old, new = two(owner)
    feed(old, WWW, {**span(10, MOVED - DAY, {WWW: 9, f"{WWW}x": 5}), **span(3, D3, {f"{WWW}left": 1})})
    feed(new, OTHER, span(3, D3, {f"{OTHER}en/": 8}))
    to, host = page(new, f"{OTHER}en/"), OTHER.split("/")[2]
    PageUrl.objects.filter(key__in=(host, f"{host}/")).delete()
    key = addresses.page_key(OTHER)[0]
    PageUrl.objects.create(workspace=to.workspace, page=to, key=key, host=host, path="/", kind="redirect")
    page(old, WWW, OTHER)
    page(old, f"{WWW}x", OTHER)
    tally()
    said = look(owner, move(owner, old, new), show="all")
    assert states(said) == {
        WWW: (f"{OTHER}en/", "redirect", "across"),
        f"{WWW}x": (f"{OTHER}en/", "redirect", "home"),
    }
