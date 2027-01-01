"""Pages that moved: an old address and a new one as one page, and undoing it (docs/decisions/0174).
Every page and figure is made up. Nothing is fetched."""

from __future__ import annotations

import contextlib
import importlib
import itertools
import random
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from django.apps import apps
from django.db import connection, transaction
from django.test import Client

from briefs.models import Job
from changes.models import Move
from changes.moves import Refused, holder, kept_apart, of_site, part
from changes.moves import join as make_one
from changes.moves import leads as leads_of
from changes.moves import live as live_of
from googledata import sitepages
from googledata.models import SearchAddress
from sites import finding, indexing
from sites.models import Page, PageUrl, Site, SitePage, SiteScope

from .helpers import send
from .test_page_log import changes, ok
from .test_search_console import D3, fake  # noqa: F401 - a fixture
from .test_seo_tests import CHANGED, figured, result, start  # noqa: F401 - fixtures
from .test_site_index import (  # noqa: F401 - fixtures
    CARS,
    HOTELS,
    by_path,
    fixture_site,
    place,
    read,
    site_web,
    web,
)
from .test_site_pages import find, make_site

pytestmark = pytest.mark.django_db(transaction=True)
AT = "https://example.com/au/"
DAY = timedelta(days=1)

# Random walks for each seed.
ROUNDS = 25
# Ways a site can change, for each seed.
SITES = 6
# Walks that once gave a page another's address, or left what it said before with no page.
KNOWN = [
    [
        "redirect hotels > flights",
        "redirect flights > hotels",
        "canonical hotels > cars",
        "undo flights > hotels",
    ],
    ["canonical cars > flights", "join cars > hotels", "canonical hotels > flights", "undo cars > hotels"],
    [
        "redirect hotels > flights",
        "redirect flights > hotels",
        "redirect hotels > hotels/",
        "undo flights > hotels",
    ],
]


def moves(client, site, **query) -> list[dict]:
    said = client.get(f"/api/sites/{site}/moves", query)
    assert said.status_code == 200, said.content
    return said.json()["rows"]


def join(client, site, *pairs, status=200, **more) -> dict:
    body = {"moves": [{"old": old, "new": new} for old, new in pairs], **more}
    said = send(client, "post", f"/api/sites/{site}/moves", body)
    assert said.status_code == status, said.content
    return said.json()


def undo(client, site, move, to="apart", status=200) -> dict:
    said = send(client, "post", f"/api/sites/{site}/moves/{move['id']}/{to}", {})
    assert said.status_code == status, said.content
    return said.json()


def urls() -> dict[str, tuple[str, str]]:
    """The page each address leads to, and how."""
    rows = PageUrl.objects.values_list("key", "page__address", "kind")
    return {key.removeprefix("example.com/au/"): (a.removeprefix(AT), kind) for key, a, kind in rows}


def leads() -> dict[str, str]:
    return {key: to for key, (to, _) in urls().items()}


def listed(site) -> set[str]:
    rows = SitePage.objects.filter(site_id=site).values_list("page__address", flat=True)
    return {address.removeprefix(AT) for address in rows}


def redirects(replies, old: str, new: str) -> None:
    replies[f"/au/{old}"] = httpx.Response(301, headers={"location": f"/au/{new}"})


# --- redirects --------------------------------------------------------------------------------


def test_a_redirect_joins_two_pages_and_undoing_it_lasts(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    before = urls()
    redirects(replies, "flights", "hotels")
    read(client, made)
    assert urls()["flights"] == ("hotels", "redirect") and listed(site) == {"hotels", "cars"}
    [move] = moves(client, site)
    assert (move["old"], move["page"]["address"], move["how"]) == (f"{AT}flights", f"{AT}hotels", "redirect")
    assert move["day"] and not move["apart"] and move["by"] == ""
    assert undo(client, site, move)["apart"]
    assert urls() == before and listed(site) == {"flights", "hotels", "cars"}
    # The redirect is still there, and is still seen for what it is.
    read(client, made)
    read(client, made)
    assert urls() == before and "flights" in listed(site)
    assert by_path("/au/flights").mark == "redirected"
    assert [m["apart"] for m in moves(client, site)] == [True]
    # Changed their mind.
    assert not undo(client, site, move, "together")["apart"]
    assert urls()["flights"][0] == "hotels" and Move.objects.count() == 1
    assert moves(client, site)[0]["how"] == "redirect"


def test_a_page_that_moves_to_an_address_nobody_knew_can_be_undone(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    page = by_path("/au/flights")
    redirects(replies, "flights", "planes")
    replies["/au/planes"] = ok(CARS)
    read(client, made)
    page.refresh_from_db()
    assert page.address == f"{AT}planes" and urls()["flights"] == ("planes", "redirect")
    [move] = moves(client, site)
    undo(client, site, move)
    assert urls()["flights"] == ("flights", "current") and urls()["planes"] == ("planes", "current")
    assert Page.objects.count() == 4 and {"flights", "planes"} <= listed(site)
    read(client, made)
    assert urls()["flights"] == ("flights", "current")
    undo(client, site, move, "together")
    assert urls()["flights"][0] == "planes" and "flights" not in listed(site)


def test_a_page_that_moves_twice_is_undone_one_step_at_a_time(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    redirects(replies, "flights", "hotels")
    read(client, made)
    redirects(replies, "hotels", "cars")
    redirects(replies, "flights", "cars")
    read(client, made)
    assert {to for to, _ in urls().values()} == {"cars"}
    second, first = moves(client, site)
    assert (first["old"], second["old"]) == (f"{AT}flights", f"{AT}hotels")
    assert first["page"]["address"] == f"{AT}cars"
    undo(client, site, second)
    assert leads() == {
        "flights": "hotels",
        "hotels": "hotels",
        "cars": "cars",
    }
    undo(client, site, second, "together")
    undo(client, site, first)
    assert leads() == {
        "flights": "flights",
        "hotels": "cars",
        "cars": "cars",
    }
    # It redirects straight there now, which is still the page it was taken apart from.
    read(client, made)
    assert urls()["flights"][0] == "flights"
    # Nor when the page between them has been taken out too.
    undo(client, site, second)
    read(client, made)
    assert leads() == {"flights": "flights", "hotels": "hotels", "cars": "cars"}


def test_a_redirect_turned_around_leaves_both_pages_whole(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    flights = replies["/au/flights"]
    redirects(replies, "flights", "hotels")
    read(client, made)
    replies["/au/flights"] = flights
    redirects(replies, "hotels", "flights")
    read(client, made)
    assert {to for key, (to, _) in urls().items() if key != "cars"} == {"flights"}
    [move] = moves(client, site)
    assert (move["old"], move["page"]["address"]) == (f"{AT}hotels", f"{AT}flights")
    found = client.get(
        f"/api/sites/{site}/marks",
        {"start": move["day"], "end": move["day"], "page": move["page"]["id"]},
    ).json()["marks"]
    [mark] = [m for m in found if m["kind"] == "move"]
    assert mark["title"] == f"Moved from {AT}hotels"
    undo(client, site, move)
    assert urls()["flights"][0] == "flights" and urls()["hotels"] == ("hotels", "current")
    read(client, made)
    assert urls()["hotels"] == ("hotels", "current") and len(moves(client, site)) == 1


def test_a_slash_added_later_does_not_undo_an_undoing(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    hotels = replies["/au/hotels"]
    redirects(replies, "flights", "hotels")
    read(client, made)
    undo(client, site, moves(client, site)[0])
    redirects(replies, "flights", "hotels/")
    redirects(replies, "hotels", "hotels/")
    replies["/au/hotels/"] = hotels
    read(client, made)
    read(client, made)
    assert leads()["flights"] == "flights" and leads()["hotels"] == "hotels/"


def test_a_page_joined_to_another_is_only_ever_where_it_is(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    replies["/au/flights"] = ok(CARS)
    read(client, made)
    ids = {name: str(by_path(f"/au/{name}").id) for name in ("flights", "hotels", "cars")}
    join(client, site, ("/au/flights", "/au/hotels"), ("/au/flights", "/au/cars"))
    assert leads() == {"flights": "cars", "hotels": "hotels", "cars": "cars"}
    [move] = moves(client, site)
    assert move["page"]["id"] == ids["cars"] and moves(client, site, page_id=ids["hotels"]) == []
    # What it said went along.
    assert changes(client, made, page_id=ids["hotels"]) == []
    assert len(changes(client, made, page_id=ids["cars"])) == 1
    undo(client, site, move)
    assert urls()["flights"] == ("flights", "current") and str(by_path("/au/flights").id) == ids["flights"]
    assert leads()["hotels"] == "hotels" and leads()["cars"] == "cars"


def test_the_last_step_joined_first_is_undone_whole(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    site = made["id"]
    read(client, made)
    join(client, site, ("/au/hotels", "/au/cars"))
    join(client, site, ("/au/flights", "/au/hotels"))
    first = next(m for m in moves(client, site) if m["old"].endswith("hotels"))
    undo(client, site, first)
    assert leads() == {"flights": "hotels", "hotels": "hotels", "cars": "cars"}
    second = next(m for m in moves(client, site) if m["old"].endswith("flights"))
    undo(client, site, second)
    assert leads() == {"flights": "flights", "hotels": "hotels", "cars": "cars"}


# Hundreds of tries, each undone again in one transaction, which no request does.
@pytest.mark.no_lock_order_check
def test_whatever_is_joined_and_undone_each_move_is_true_and_can_be_undone(fixture_site):  # noqa: F811
    """Every way to join and undo three pages, three steps deep."""
    client, made, _, _ = fixture_site
    read(client, made)
    site = Site.objects.get(id=made["id"])
    workspace = site.workspace
    pairs = list(itertools.permutations([f"{AT}{name}" for name in ("flights", "hotels", "cars")], 2))
    keys = [f"example.com/au/{name}" for name in ("flights", "hotels", "cars")]
    seen = 0

    def walk(steps: tuple[str, ...]) -> None:
        nonlocal seen
        seen += 1
        said = list(of_site(workspace, site))
        going = [m for m in said if not m.apart]
        assert len({m.old_key for m in going}) == len(going), steps
        for move in said:
            assert (holder(workspace, move.old_key) == holder(workspace, move.new_key)) != move.apart, steps
        # Each move is one branch: as many as it takes, so none is lost and each can be undone.
        ends = {holder(workspace, key) for key in keys}
        assert len(going) == len(keys) - len(ends), steps
        if len(steps) == 3:
            return
        for old, new in pairs:
            with transaction.atomic():
                with contextlib.suppress(Refused):
                    make_one(workspace, site, old, new, day=None, author=None)
                    walk((*steps, f"{old} > {new}"))
                transaction.set_rollback(True)
        for move in going:
            with transaction.atomic():
                part(workspace, Move.objects.get(id=move.id))
                ends = [holder(workspace, key) for key in (move.old_key, move.new_key)]
                assert None not in ends and ends[0] != ends[1], (steps, move.old, move.new)
                assert kept_apart(workspace.id, move.old_key, move.new_key, ends[1])
                assert kept_apart(workspace.id, move.new_key, move.old_key, ends[0])
                walk((*steps, f"undo {move.old} > {move.new}"))
                transaction.set_rollback(True)

    walk(())
    assert seen > 100


@pytest.mark.no_lock_order_check
@pytest.mark.parametrize("first", ["join", "redirect"])
def test_every_page_is_itself_again_when_all_is_undone(fixture_site, monkeypatch, first):  # noqa: F811
    """Joins, redirects turned around and passed on, and undos, three steps deep. Which pages the first
    step is between makes no difference."""
    client, made, _, _ = fixture_site
    read(client, made)
    site = Site.objects.get(id=made["id"])
    workspace, was = site.workspace, pages_of()
    monkeypatch.setattr(indexing.jobs, "leased", lambda job: transaction.atomic())
    rules = finding.Rules(list(SiteScope.objects.filter(site=site)), [], [], {})
    job = Job(workspace=workspace)
    names = ["flights", "hotels", "cars"]
    seen = 0

    def redirect(old: str, new: str) -> bool:
        """As a read that finds it. Only an address that is a page's own is read."""
        page = Page.objects.get(id=pages_of()[old])
        if page.address != AT + old:
            return False
        found = indexing.Outcome(page.id, page.address, final=AT + new, status=200, text="Words", title=new)
        indexing.write_one(job, site.id, found, rules)
        return True

    def check(steps: tuple[str, ...]) -> None:
        now, to = pages_of(), leads_of(workspace)
        # What every page said before is with the page its address is on.
        for name in names:
            assert was[name] in now.values() or str(to[UUID(was[name])]) == now[name], steps
        for turn in (1, -1):
            with transaction.atomic():
                for move in list(live_of(workspace).order_by("old_key"))[::turn]:
                    part(workspace, Move.objects.get(id=move.id))
                assert pages_of() == was, steps
                assert {p.address.removeprefix(AT): str(p.id) for p in Page.objects.all()} == was, steps
                assert listed(site.id) == set(names), steps
                transaction.set_rollback(True)

    def walk(steps: tuple[str, ...]) -> None:
        nonlocal seen
        seen += 1
        check(steps)
        if len(steps) == 3:
            return
        ways = [(how, *pair) for how in ("join", "redirect") for pair in itertools.permutations(names, 2)]
        for how, old, new in ways if steps else [(first, "flights", "hotels")]:
            with transaction.atomic():
                with contextlib.suppress(Refused):
                    if how == "join":
                        make_one(workspace, site, AT + old, AT + new, day=None, author=None)
                    if how == "join" or redirect(old, new):
                        walk((*steps, f"{how} {old} > {new}"))
                transaction.set_rollback(True)
        for move in list(live_of(workspace)):
            with transaction.atomic():
                part(workspace, Move.objects.get(id=move.id))
                walk((*steps, f"undo {move.old} > {move.new}"))
                transaction.set_rollback(True)

    walk(())
    assert seen > 50


@pytest.mark.no_lock_order_check
@pytest.mark.parametrize("seed", range(3))
def test_no_page_ever_has_what_was_anothers(fixture_site, monkeypatch, seed):  # noqa: F811
    """Joins, undos, redirects and canonicals in any order, to a slash and to an address nobody had too."""
    client, made, _, _ = fixture_site
    read(client, made)
    site = Site.objects.get(id=made["id"])
    workspace, was = site.workspace, pages_of()
    monkeypatch.setattr(indexing.jobs, "leased", lambda job: transaction.atomic())
    rules = finding.Rules(list(SiteScope.objects.filter(site=site)), [], [], {})
    job, chance = Job(workspace=workspace), random.Random(seed)
    names = [*was, "hotels/", "flights/"]

    def check(steps: list[str]) -> None:
        for page in Page.objects.filter(urls__isnull=False).distinct():
            kinds = dict(PageUrl.objects.filter(page=page).values_list("key", "kind"))
            own = page.address.removeprefix("https://")
            assert [key for key, kind in kinds.items() if kind == "current"] == [own], steps
            name = own.rsplit("au/", 1)[1]
            if name not in was or str(page.id) == was[name]:
                continue
            # Only a page that took an address nobody had leaves its old one to a new page. What it said
            # before is at the new address, or where that went since.
            assert str(page.id) not in was.values(), steps
            kept = Page.objects.get(id=was[name])
            there = kept.address.removeprefix(AT)
            assert there not in was, (steps, name, there)
            # A canonical is no move, so nothing leads on from a page that only one gave away.
            alias = not Page.objects.filter(address=kept.address, urls__isnull=False).exists()
            assert kept.urls.exists() or kept.id in leads_of(workspace) or alias, (steps, name, there)

    for known in [KNOWN[seed], *[None] * ROUNDS]:
        steps: list[str] = []
        with transaction.atomic():
            for at in range(len(known) if known else chance.randint(3, 7)):
                how = chance.choice(["join", "redirect", "canonical", "redirect", "canonical", "undo"])
                old, new = chance.sample(names, 2)
                if known:
                    how, old, _, new = known[at].split()
                steps.append(f"{how} {old} > {new}")
                if how == "undo":
                    if going := list(live_of(workspace).order_by("old_key", "new_key")):
                        said = [m for m in going if known and (m.old, m.new) == (AT + old, AT + new)]
                        part(workspace, Move.objects.get(id=chance.choice(said or going).id))
                elif how == "join":
                    with contextlib.suppress(Refused):
                        make_one(workspace, site, AT + old, AT + new, day=None, author=None)
                elif page := Page.objects.filter(address=AT + old, urls__isnull=False).first():
                    to = {"final": AT + new} if how == "redirect" else {"canonical": AT + new}
                    found = indexing.Outcome(page.id, page.address, status=200, text="Words", title=new, **to)
                    indexing.write_one(job, site.id, found, rules, again=how == "redirect")
                check(steps)
            while move := live_of(workspace).order_by("new_key", "old_key").first():
                part(workspace, Move.objects.get(id=move.id))
                check([*steps, "undo all"])
            transaction.set_rollback(True)


def test_a_chain_taken_apart_stays_apart_however_it_was_made(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    redirects(replies, "flights", "cars")
    redirects(replies, "hotels", "cars")

    def at(old: str) -> dict:
        return next(m for m in moves(client, site) if m["old"].endswith(old))

    join(client, site, ("/au/hotels", "/au/cars"), ("/au/flights", "/au/hotels"))
    undo(client, site, at("hotels"))
    undo(client, site, at("flights"))
    read(client, made)
    assert leads() == {"flights": "flights", "hotels": "hotels", "cars": "cars"}
    # Joined again and undone again.
    undo(client, site, at("hotels"), "together")
    undo(client, site, at("hotels"))
    read(client, made)
    assert leads() == {"flights": "flights", "hotels": "hotels", "cars": "cars"}


def test_an_undoing_never_touches_another_move(fixture_site):  # noqa: F811
    """What a move brought can have left since, and come back by a move of its own."""
    client, made, _, _ = fixture_site
    site = made["id"]
    read(client, made)

    def at(old: str, new: str) -> dict:
        rows = Move.objects.filter(old_key__endswith=f"/{old}", new_key__endswith=f"/{new}")
        return {"id": str(rows.get().id)}

    join(client, site, ("/au/flights", "/au/hotels"), ("/au/hotels", "/au/cars"))
    undo(client, site, at("flights", "hotels"))
    join(client, site, ("/au/flights", "/au/cars"))
    undo(client, site, at("hotels", "cars"))
    assert leads() == {"flights": "cars", "hotels": "hotels", "cars": "cars"}
    undo(client, site, at("flights", "cars"))
    # One no page had becomes one when a page was joined to it.
    join(client, site, ("/au/old", "/au/hotels"))
    join(client, site, ("/au/flights", "/au/old"))
    join(client, site, ("/au/old", "/au/cars"))
    undo(client, site, at("old", "cars"))
    assert leads() == {"flights": "old", "old": "old", "hotels": "hotels", "cars": "cars"}
    undo(client, site, at("flights", "old"))
    assert leads() == {"flights": "flights", "old": "old", "hotels": "hotels", "cars": "cars"}


@pytest.mark.parametrize("then", ["old", "own"])
def test_a_page_moves_on_after_its_redirect_was_turned_around(fixture_site, then):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    flights = replies["/au/flights"]
    redirects(replies, "flights", "hotels")
    read(client, made)
    replies["/au/flights"] = flights
    redirects(replies, "hotels", "flights")
    read(client, made)
    if then == "old":
        join(client, site, ("/au/hotels", "/au/cars"))
        assert leads() == {"flights": "flights", "hotels": "cars", "cars": "cars"}
    else:
        redirects(replies, "flights", "cars")
        read(client, made)
        said = {
            (m["old"].removeprefix(AT), m["page"]["address"].removeprefix(AT)) for m in moves(client, site)
        }
        assert said == {("hotels", "cars"), ("flights", "cars")}
        undo(client, site, next(m for m in moves(client, site) if m["old"].endswith("flights")))
        assert leads() == {"flights": "flights", "hotels": "flights", "cars": "cars"}
    undo(client, site, next(m for m in moves(client, site) if m["old"].endswith("hotels")))
    assert leads() == {"flights": "flights", "hotels": "hotels", "cars": "cars"}
    assert listed(site) == {"flights", "hotels", "cars"}


def pages_of() -> dict[str, str]:
    """The ID of the page each address is on."""
    return {key.rsplit("/", 1)[-1]: str(id_) for key, id_ in PageUrl.objects.values_list("key", "page_id")}


def test_each_page_gets_its_own_history_back_after_a_redirect_turned_around(fixture_site):  # noqa: F811
    """Flights moved to hotels, back again, and then on to cars, undone in either order."""
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    was, flights = pages_of(), replies["/au/flights"]
    for first, second in (("hotels", "flights"), ("flights", "hotels")):
        join(client, site, ("/au/flights", "/au/hotels"))
        redirects(replies, "hotels", "flights")
        replies["/au/flights"] = flights
        read(client, made)
        join(client, site, ("/au/flights", "/au/cars"))
        # While they are one, what each said is the page's.
        workspace = Site.objects.get(id=site).workspace
        joined = {str(old): str(new) for old, new in leads_of(workspace).items()}
        assert joined == {was["flights"]: was["cars"], was["hotels"]: was["cars"]}
        for name in (first, second):
            undo(client, site, next(m for m in moves(client, site) if m["old"].endswith(name)))
        assert pages_of() == was
        assert {p.address.rsplit("/", 1)[-1]: str(p.id) for p in Page.objects.all()} == was
        Move.objects.all().delete()


def test_the_old_address_of_a_turned_around_redirect_moves_elsewhere(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    was, flights = pages_of(), replies["/au/flights"]
    redirects(replies, "flights", "hotels")
    read(client, made)
    replies["/au/flights"] = flights
    redirects(replies, "hotels", "flights")
    read(client, made)
    join(client, site, ("/au/hotels", "/au/cars"))
    assert pages_of() == {**was, "hotels": was["cars"]}
    undo(client, site, next(m for m in moves(client, site) if m["page"]["address"].endswith("cars")))
    assert pages_of() == was


def test_an_undoing_never_gives_an_address_to_a_page_it_was_not_on(fixture_site):  # noqa: F811
    """Flights was only another address of hotels, moved to cars, and then cars redirected to it."""
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    was = pages_of()
    plain = replies["/au/flights"]
    replies["/au/flights"] = ok(CARS.replace("<head>", f'<head><link rel="canonical" href="{AT}hotels">', 1))
    read(client, made)
    join(client, site, ("/au/flights", "/au/cars"))
    replies["/au/flights"] = plain
    redirects(replies, "cars", "flights")
    read(client, made)
    assert leads() == {"flights": "flights", "cars": "flights", "hotels": "hotels"}
    undo(client, site, next(m for m in moves(client, site) if m["old"].endswith("cars")))
    assert leads() == {"flights": "flights", "cars": "cars", "hotels": "hotels"}
    assert pages_of()["cars"] == was["cars"] and pages_of()["hotels"] == was["hotels"]


def naming(canonical: str):
    return ok(CARS.replace("<head>", f'<head><link rel="canonical" href="{AT}{canonical}">', 1))


@pytest.mark.parametrize("how", ["redirect", "mirror", "canonicals"])
def test_pages_that_lead_to_each_other_are_read_as_one_of_them(fixture_site, how):  # noqa: F811
    """A page whose canonical names an address that leads back to it. The same on every run."""
    client, made, _, replies = fixture_site
    kept = "flights" if how == "mirror" else "hotels"
    gone = "hotels" if how == "mirror" else "flights"
    replies[f"/au/{kept}"] = naming(gone)
    replies[f"/au/{gone}"] = naming(kept)
    if how != "canonicals":
        redirects(replies, gone, kept)
    ends = []
    for _ in range(3):
        read(client, made)
        [page] = Page.objects.filter(urls__isnull=False).exclude(address=f"{AT}cars").distinct()
        assert page.mark == "" and page.profile_version is not None
        assert listed(made["id"]) == {page.address.removeprefix(AT), "cars"}
        ends.append(page.address.removeprefix(AT))
        site = Site.objects.get(id=made["id"])
        assert site.index_read == 2
        assert site.index_read + site.index_excluded + site.index_failed == site.index_total
    assert len(set(ends)) == 1 and (how == "canonicals" or ends[0] == kept)


@pytest.mark.parametrize("how", ["redirect", "canonical"])
def test_a_page_goes_back_to_an_address_when_its_canonical_says_so(fixture_site, how):  # noqa: F811
    client, made, _, replies = fixture_site
    flights = replies["/au/flights"]
    replies["/au/flights"] = naming("x")
    if how == "redirect":
        redirects(replies, "flights", "x")
    replies["/au/x"] = flights
    read(client, made)
    assert listed(made["id"]) == {"x", "hotels", "cars"}
    replies["/au/flights"], replies["/au/x"] = flights, naming("flights")
    read(client, made)
    page = by_path("/au/flights")
    assert listed(made["id"]) == {"flights", "hotels", "cars"} and page.profile_version is not None


@pytest.mark.parametrize("seed", range(2))
def test_every_run_ends_with_each_page_read(fixture_site, seed):  # noqa: F811
    """Redirects and canonicals between five addresses, two of them not in the sitemap, changing between
    runs."""
    client, made, _, replies = fixture_site
    chance, there = random.Random(seed), ["flights", "hotels", "cars", "x", "y"]
    for n in range(SITES):
        says = {
            "flights": "canonical x",
            "x": "redirect flights",
            "hotels": "redirect x",
            "cars": "",
            "y": "",
        }
        for name in there if n or seed else []:
            to = chance.choice([other for other in there if other != name])
            says[name] = chance.choice(["", f"redirect {to}", f"canonical {to}"])
        for name, said in says.items():
            how, _, to = said.partition(" ")
            replies[f"/au/{name}"] = naming(to) if how == "canonical" else ok(CARS)
            if how == "redirect":
                redirects(replies, name, to)
        for _ in range(2):
            read(client, made)
            site = Site.objects.get(id=made["id"])
            assert site.index_status == "done", says
            assert site.index_read + site.index_excluded + site.index_failed == site.index_total, says
            for row in SitePage.objects.filter(site=site).select_related("page"):
                assert row.read_at is not None and row.read_at >= site.index_started, (says, row.page.address)
                assert row.page.mark not in ("redirected", "canonical"), (says, row.page.address)
                assert row.page.mark or row.page.profile_version is not None, (says, row.page.address)


def test_a_redirect_turns_around_from_an_address_the_site_skips(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    flights = replies["/au/flights"]
    redirects(replies, "flights", "new/f")
    replies["/au/new/f"] = flights
    read(client, made)
    redirects(replies, "new/f", "hotels")
    read(client, made)
    Site.objects.filter(id=made["id"]).update(exclude=["/au/new/"])
    replies["/au/flights"] = flights
    redirects(replies, "hotels", "flights")
    read(client, made)
    page = by_path("/au/flights")
    assert page.mark == "" and page.profile_version is not None and listed(made["id"]) == {"flights", "cars"}


def test_undoing_a_move_loses_no_links(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    read(client, made)
    join(client, made["id"], ("/au/flights", "/au/hotels"))
    SitePage.objects.update(linked_on="2026-11-01")
    undo(client, made["id"], moves(client, made["id"])[0])
    # Not known, so the next check can't say its links went.
    linked = SitePage.objects.filter(linked_on__isnull=False).values_list("page__address", flat=True)
    assert set(linked) == {f"{AT}cars"}


def test_a_redirect_turned_around_puts_the_page_back_on_each_sites_list(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    narrow = make_site(client, name="Narrow", home=f"{AT}flights")
    SitePage.objects.create(
        workspace_id=by_path("/au/flights").workspace_id, site_id=narrow["id"], page=by_path("/au/flights")
    )
    join(client, site, ("/au/flights", "/au/hotels"))
    assert listed(narrow["id"]) == set()
    redirects(replies, "hotels", "flights")
    read(client, made)
    assert listed(narrow["id"]) == {"flights"}
    undo(client, site, next(m for m in moves(client, site) if m["old"].endswith("hotels")))
    assert listed(narrow["id"]) == {"flights"} and listed(site) == {"flights", "hotels", "cars"}


def test_another_site_keeps_the_old_pages_history(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    also = make_site(client, name="Also", sitemaps=["https://example.com/sitemap.xml"])
    find(client, also)
    bare = make_site(client, name="Bare")
    narrow = make_site(client, name="Narrow", home="https://example.com/au/flights")
    read(client, made)
    replies["/au/flights"] = ok(CARS)
    read(client, made)
    assert len(changes(client, also)) == 1
    join(client, made["id"], ("/au/flights", "/au/hotels"))
    assert [c["page"]["address"] for c in changes(client, also)] == [f"{AT}hotels"]
    # One that listed neither page gets neither back.
    undo(client, made["id"], moves(client, made["id"])[0])
    assert "flights" in listed(also["id"]) and listed(bare["id"]) == listed(narrow["id"]) == set()


def test_a_bad_pair_holds_up_none_of_the_rest(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    long = "/" + "a" * 3000
    said = join(
        client,
        made["id"],
        (long, "/au/hotels"),
        ("old-page.html", "/au/hotels"),
        ("", "/au/hotels"),
        ("https://old.example/a", "/au/hotels"),
        ("/au/flights", "/au/hotels"),
    )
    assert (said["joined"], said["outside"], len(said["problems"])) == (2, 1, 3)
    assert all(p["why"].startswith("Not an address") for p in said["problems"])


def test_a_slash_or_a_capital_is_no_move(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    redirects(replies, "flights", "Flights/")
    replies["/au/Flights/"] = ok(CARS)
    read(client, made)
    assert urls()["flights"][1] == "redirect" and moves(client, made["id"]) == []


def test_a_canonical_is_no_move_and_does_not_undo_an_undoing(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    redirects(replies, "flights", "hotels")
    read(client, made)
    [move] = moves(client, site)
    undo(client, site, move)
    replies["/au/flights"] = ok(HOTELS.replace("</head>", '<link rel="canonical" href="/au/hotels"></head>'))
    read(client, made)
    assert urls()["flights"][0] == "flights" and by_path("/au/flights").mark == "canonical"
    undo(client, site, move, "together")
    replies["/au/cars"] = replies["/au/flights"]
    read(client, made)
    assert urls()["cars"] == ("hotels", "variant") and len(moves(client, site)) == 1


# --- what someone says ---------------------------------------------------------------------------


def test_someone_says_a_page_moved_and_reading_keeps_it(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    site = made["id"]
    read(client, made)
    before = urls()
    said = join(client, site, ("/au/flights", f"{AT}hotels#top"), day="2026-11-02")
    assert said == {"joined": 1, "problems": [], "outside": 0}
    assert urls()["flights"] == ("hotels", "former") and listed(site) == {"hotels", "cars"}
    # The old address still answers, and is still in the sitemap.
    find(client, made)
    read(client, made)
    assert urls()["flights"] == ("hotels", "former") and listed(site) == {"hotels", "cars"}
    [move] = moves(client, site, page_id=str(by_path("/au/hotels").id))
    assert (move["day"], move["how"]) == ("2026-11-02", "person") and move["by"]
    marks = client.get(f"/api/sites/{site}/marks", {"start": "2026-11-01", "end": "2026-11-03"}).json()
    [mark] = marks["marks"]
    assert (mark["kind"], mark["title"], mark["start"]) == ("move", "1 page moved", "2026-11-02")
    undo(client, site, move)
    assert urls() == before and listed(site) == {"flights", "hotels", "cars"}
    assert moves(client, site, page_id=str(by_path("/au/hotels").id)) == []


def test_an_address_no_page_had_can_be_joined_and_undone(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    site = made["id"]
    join(client, site, ("https://old.example/flights", "/au/flights"))
    assert PageUrl.objects.get(key="old.example/flights").page == by_path("/au/flights")
    [move] = moves(client, site)
    assert move["day"] is None
    undo(client, site, move)
    assert not PageUrl.objects.filter(key="old.example/flights").exists() and Page.objects.count() == 3
    undo(client, site, move, status=409)


def test_a_list_joins_what_it_can_and_says_why_not_the_rest(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    pairs = [
        ("/au/old", "/au/flights"),
        ("/au/old", "/au/flights"),
        ("/au/cars", "/au/cars"),
        ("/au/cars", "/au/nowhere"),
        ("ftp://example.com/a", "/au/cars"),
    ]
    said = join(client, made["id"], *pairs)
    assert said["joined"] == 1
    why = {(p["old"], p["new"]): p["why"] for p in said["problems"]}
    assert why[pairs[0]] == "They are one page already"
    assert why[pairs[2]] == "The two addresses are the same"
    assert why[pairs[3]] == "The new address isn’t one of this site’s pages"
    assert why[pairs[4]].startswith("Not an address")


def test_every_site_that_lists_the_page_follows(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    also = make_site(client, name="Also", sitemaps=["https://example.com/sitemap.xml"])
    find(client, also)
    # One that covers the old page alone has nothing to list in its place.
    narrow = make_site(client, name="Narrow", home="https://example.com/au/flights")
    SitePage.objects.create(
        workspace=by_path("/au/flights").workspace, site_id=narrow["id"], page=by_path("/au/flights")
    )
    join(client, made["id"], ("/au/flights", "/au/hotels"))
    assert listed(also["id"]) == {"hotels", "cars"} and listed(narrow["id"]) == set()
    undo(client, also["id"], moves(client, also["id"])[0])
    assert listed(made["id"]) == listed(also["id"]) == {"flights", "hotels", "cars"}
    assert listed(narrow["id"]) == {"flights"}


def test_only_who_manages_sites_can_join_pages(fixture_site, place):  # noqa: F811
    client, made, _, _ = fixture_site
    site = made["id"]
    join(client, site, ("/au/flights", "/au/hotels"))
    member = Client()
    member.force_login(place["people"]["member"])
    [move] = moves(member, site)
    join(member, site, ("/au/cars", "/au/hotels"), status=403)
    undo(member, site, move, status=403)
    other = make_site(client, name="Elsewhere", home="https://other.example/")
    undo(client, other["id"], move, status=404)


# --- one history -----------------------------------------------------------------------------------


def clicks(site, page) -> int:
    found = sitepages.figures_by_page(page.workspace, site, [(D3 - DAY * 27, D3)])
    return found[page.id]["clicks"] if page.id in found else 0


def test_figures_of_both_addresses_are_one_history_until_it_is_undone(figured):  # noqa: F811
    client, site, pages = figured
    old, new = pages[1], pages[2]
    apart = clicks(site, old), clicks(site, new)
    join(client, site, (old.address, new.address), day=CHANGED.isoformat())
    assert (clicks(site, old), clicks(site, new)) == (0, sum(apart))
    detail = client.get(f"/api/sites/{site}/pages/{new.id}", {"range": "28"}).json()
    assert sum(point["now"]["clicks"] for point in detail["points"]) == sum(apart)
    rows = client.get(f"/api/sites/{site}/pages", {"range": "28"}).json()["rows"]
    assert old.address not in {r["address"] for r in rows}
    assert next(r for r in rows if r["id"] == str(new.id))["now"]["clicks"] == sum(apart)
    # Search Console's own list is by address, as Google has it. Both lead to the page.
    table = client.get(f"/api/sites/{site}/performance/table", {"by": "pages", "range": "28"}).json()
    ids = {r["address"] or r["name"]: r["page"] and r["page"]["id"] for r in table["rows"]}
    assert ids[old.address] == ids[new.address] == str(new.id)
    assert SearchAddress.objects.filter(address=old.address).exists()
    undo(client, site, moves(client, site)[0])
    assert (clicks(site, old), clicks(site, new)) == apart


def test_an_seo_test_follows_its_page_and_compares_with_none_that_moved(figured):  # noqa: F811
    client, site, pages = figured
    test = start(client, site, pages=[str(pages[0].id)])
    before = result(client, site, test)
    join(client, site, (pages[1].address, pages[2].address), day=CHANGED.isoformat())
    join(client, site, (pages[0].address, pages[3].address), day=(CHANGED + DAY * 3).isoformat())
    # It is the same page, so the day has its test.
    start(client, site, 409, pages=[str(pages[3].id)])
    after = result(client, site, test)
    assert [p["page"]["id"] for p in after["pages"]] == [str(pages[3].id)]
    assert after["was"]["clicks"] > before["was"]["clicks"]
    assert [c["day"] for c in after["changes"]] == [(CHANGED + DAY * 3).isoformat()]
    assert {s["page"]["id"] for s in after["similar"]} == {str(p.id) for p in pages[4:]}


def test_what_the_old_page_said_is_in_the_new_ones_changes(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site = made["id"]
    read(client, made)
    replies["/au/flights"] = ok(CARS)
    read(client, made)
    old, new = by_path("/au/flights"), by_path("/au/hotels")
    join(client, site, ("/au/flights", "/au/hotels"))
    [row] = changes(client, made, page_id=str(new.id))
    assert "title" in row["changed"] and row["page"]["id"] == str(new.id)
    undo(client, site, moves(client, site)[0])
    assert changes(client, made, page_id=str(new.id)) == []
    assert changes(client, made)[0]["page"]["id"] == str(old.id)


def test_redirects_from_before_this_can_be_undone(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    redirects(replies, "flights", "hotels")
    read(client, made)
    Move.objects.all().delete()
    importlib.import_module("changes.migrations.0005_moves").earlier(apps, connection.schema_editor())
    [move] = moves(client, made["id"])
    assert (move["old"], move["day"]) == (f"{AT}flights", None)
    undo(client, made["id"], move)
    assert urls()["flights"] == ("flights", "current") and Page.objects.count() == 3


def test_a_canonical_from_before_this_goes_back_with_its_page(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    read(client, made)
    replies["/au/flights"] = ok(CARS.replace("<head>", f'<head><link rel="canonical" href="{AT}hotels">', 1))
    read(client, made)
    assert leads()["flights"] == "hotels"
    redirects(replies, "hotels", "cars")
    read(client, made)
    Move.objects.all().delete()
    importlib.import_module("changes.migrations.0005_moves").earlier(apps, connection.schema_editor())
    importlib.import_module("changes.migrations.0006_undoing_moves").aliases(apps, connection.schema_editor())
    [move] = moves(client, made["id"])
    assert move["old"] == f"{AT}hotels"
    undo(client, made["id"], move)
    assert leads() == {"flights": "hotels", "hotels": "hotels", "cars": "cars"}


def test_every_move_of_a_tested_page_is_told(figured):  # noqa: F811
    client, site, pages = figured
    test = start(client, site, pages=[str(pages[0].id)])
    join(client, site, (pages[1].address, pages[0].address), day=(CHANGED - DAY * 3).isoformat())
    join(client, site, (pages[2].address, pages[0].address), day=CHANGED.isoformat())
    assert [c["day"] for c in result(client, site, test)["changes"]] == [(CHANGED - DAY * 3).isoformat()]
