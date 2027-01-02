"""Links to a site's figures (docs/decisions/0232): what they show, and above all what they don't.
Every address, query and number is made up."""

import json
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from io import StringIO

import pytest
from django.core import signing
from django.core.management import call_command
from django.test import Client
from django.utils import timezone

from accounts.models import User, Workspace
from config.redact import redact
from googledata.models import PageDay, Property, SearchAddress, SearchPart
from sharing.models import SiteLink
from sharing.screens import SCREENS
from sharing.shows import Only, _found, filters, has
from sites.models import Site
from workspaces.redact import Redactor

from .helpers import send
from .test_google_connection import connect
from .test_performance_screen import (  # noqa: F401 - fixtures
    BEFORE,
    D2,
    DAY,
    DAYS,
    FIRST,
    GUIDE,
    SHOP,
    asked_never,
    fake,
    get,
    own_page,
    site,
)
from .test_search_console import WWW, fetch, site_for, use
from .test_search_console_provisional import fetch as fetch_newest

pytestmark = pytest.mark.django_db(transaction=True)

ALL = {"screens": list(SCREENS), "measures": ["clicks", "impressions", "ctr", "position"]}


def make(client, site_id, status=201, shows=None, **given) -> dict:
    said = send(client, "post", f"/api/sites/{site_id}/links", {"shows": {**ALL, **(shows or {})}, **given})
    assert said.status_code == status, said.content
    return said.json()


def seen(link: dict, tail="", status=200, visitor=None, **asked):
    said = (visitor or Client()).get(f"/api/view/{link['token']}{tail}", asked)
    assert said.status_code == status, said.content
    return said.json()


def screen(link: dict, name: str, status=200, **asked):
    return seen(link, f"/screens/{name}", status, **asked)


def names(said: dict) -> list[str]:
    return [row["name"] for row in said["rows"]]


def test_a_link_says_what_the_screen_does(owner, site):  # noqa: F811
    own_page(site, GUIDE)
    link = make(owner, site)
    opened = seen(link)
    assert [s["id"] for s in opened["screens"]] == list(SCREENS)
    inside = get(owner, site)["chart"]
    chart = screen(link, "chart")
    assert chart["now"] == inside["now"] and chart["before"] == inside["before"]
    assert [p["now"] for p in chart["points"]] == [p["now"] for p in inside["points"]]
    for by in ("queries", "pages", "countries", "devices", "dates"):
        ours, theirs = screen(link, by), get(owner, site, "/table", by=by)
        assert [(r["name"], r["now"], r["before"]) for r in ours["rows"]] == [
            (r["name"], r["now"], r["before"]) for r in theirs["rows"]
        ], by
    assert screen(link, "pages")["rows"][0]["title"] == "A guide to gutters"
    assert names(screen(link, "queries", q="leaf")) == ["leaf blower"]


def test_figures_not_chosen_never_leave_the_server(owner, site):  # noqa: F811
    """Not as numbers, and not by the order of the rows either."""
    link = make(owner, site, shows={"measures": ["position"]})
    plain = names(screen(link, "queries"))
    for by, drawn in SCREENS.items():
        said = screen(link, by)
        assert set(drawn.out(**said).model_dump()) == set(said)
        for numbers in _numbers(said):
            assert set(numbers) == {"position"}, by
    assert names(screen(link, "queries", sort="clicks")) == plain
    assert names(screen(link, "queries", sort="clicks", direction="asc")) == plain
    assert names(screen(link, "queries", sort="position", direction="desc")) == plain[::-1]


def _numbers(said):
    if isinstance(said, dict):
        for key, value in said.items():
            if key in ("now", "before") and value is not None:
                yield value
            else:
                yield from _numbers(value)
    elif isinstance(said, list):
        for value in said:
            yield from _numbers(value)


def test_nothing_else_of_the_workspace_is_in_any_answer(owner, site, fake):  # noqa: F811
    """Every screen there is, now and later, is walked for what must never be there."""
    page = own_page(site, GUIDE)
    workspace = Workspace.objects.get()
    person = User.objects.get()
    User.objects.filter(id=person.id).update(name="Mallory Private")
    other = Site.objects.create(workspace=workspace, name="Hidden Site", home="https://hidden.example/")
    link = make(owner, site, name="For the client", shows={"choose_dates": True})
    told = json.dumps(
        [seen(link), *(screen(link, name) for name in SCREENS), seen(link, "/site-icons")], default=str
    )
    row = SiteLink.objects.get()
    for secret in (
        "Mallory",
        person.email,
        str(person.id),
        "Hidden",
        "hidden.example",
        str(other.id),
        site,
        str(page.id),
        str(workspace.id),
        workspace.name,
        "For the client",
        str(row.id),
        row.token,
        "cost",
        "brief",
    ):
        assert secret not in told, secret


def test_only_the_screens_chosen_can_be_asked_for(owner, site):  # noqa: F811
    link = make(owner, site, shows={"screens": ["queries"]})
    assert [s["id"] for s in seen(link)["screens"]] == ["queries"]
    for name in SCREENS:
        screen(link, name, 200 if name == "queries" else 404)
    screen(link, "nothing", 404)
    # Whose page a query led to is part of another list.
    assert GUIDE not in json.dumps(screen(link, "queries"))


def test_dates_filters_and_kind_are_the_links_own(owner, site):  # noqa: F811
    link = make(owner, site, shows={"range": "7", "compare": "none", "country": "aus"})
    whole = screen(link, "chart")
    assert len(whole["points"]) == 7 and whole["before"] is None
    for asked in (
        {"range": "all"},
        {"compare": "previous"},
        {"country": ""},
        {"country": "nzl"},
        {"type": "image"},
        {"filters": "[]"},
        {"only": "[]"},
        {"measures": "clicks"},
    ):
        assert screen(link, "chart", **asked) == whole, asked
        assert seen(link, **asked) == seen(link), asked
    assert seen(link)["dates"] is None
    assert names(screen(link, "countries")) == ["aus"]
    free = make(owner, site, shows={"range": "7", "choose_dates": True})
    assert seen(free)["dates"]["first"] and len(screen(free, "chart", range="28")["points"]) == 28


def test_dates_with_no_figures_are_not_swapped_for_others(owner, site):  # noqa: F811
    old = make(owner, site, shows={"range": "2020-01-01_2020-01-31"})
    assert seen(old)["period"] is None
    screen(old, "chart", 400)
    long = make(owner, site, shows={"range": "487"})
    assert seen(long)["period"] is None
    # Nor is a comparison nobody chose made.
    year = make(owner, site, shows={"range": "7", "compare": "last_year"})
    assert seen(year)["before"] is None and screen(year, "chart")["before"] is None
    everything = make(owner, site, shows={"range": "all", "compare": "none"})
    assert seen(everything)["period"]["end"] == str(D2)


def test_a_part_of_the_site_is_all_there_is(owner, site):  # noqa: F811
    shop = make(owner, site, shows={"only": [{"on": "page", "operator": "contains", "value": "/shop"}]})
    assert names(screen(shop, "pages")) == [SHOP]
    assert names(screen(shop, "queries")) == ["gutter guard"]
    chart = screen(shop, "chart")
    # The newest days aren't kept apart by page, so there are none rather than everyone's.
    assert (chart["now"]["clicks"], chart["now"]["impressions"], chart["changing"]) == (5, 150, [])
    countries = screen(shop, "countries")
    # One of the queries behind them is one Google won't name, which it leaves out of this list.
    assert (
        sum(r["now"]["clicks"] for r in countries["rows"]) == 1
        and "Google leaves some" in countries["notes"][0]
    )
    assert sum(r["now"]["clicks"] for r in screen(shop, "dates")["rows"]) == 5
    quiet = make(
        owner, site, shows={"only": [{"on": "query", "operator": "not_contains", "value": "GUTTER"}]}
    )
    assert names(screen(quiet, "queries")) == ["leaf blower"]
    assert screen(quiet, "chart")["now"]["clicks"] == 2
    assert any("rare searches" in note for note in screen(quiet, "chart")["notes"])
    # A visitor's own search can't undo it.
    assert names(screen(quiet, "queries", q="gutter")) == []


def test_a_password_is_asked_for_before_anything_is_said(owner, site):  # noqa: F811
    link = make(owner, site, password="correct horse")
    assert link["has_password"] and "correct" not in json.dumps(link)
    assert "correct" not in SiteLink.objects.get().password
    visitor = Client()
    locked = seen(link, visitor=visitor)
    assert locked.pop("locked") is True and not any(v for k, v in locked.items() if k != "mark")
    for tail in ("/screens/chart", "/site-icons"):
        seen(link, tail, 403, visitor)
    assert SiteLink.objects.get().last_used is None

    def unlock(said: str, status: int):
        at = f"/api/view/{link['token']}/unlock"
        answer = visitor.post(at, {"password": said}, content_type="application/json")
        assert answer.status_code == status, answer.content
        return answer

    unlock("wrong horse", 403)
    cookie = unlock("correct horse", 204).cookies["oo_view"]
    assert cookie["httponly"] and cookie["samesite"] == "Strict"
    assert cookie["path"] == f"/api/view/{link['token']}"
    assert not seen(link, visitor=visitor)["locked"]
    seen(link, "/screens/chart", visitor=visitor)
    assert SiteLink.objects.get().last_used

    # It opens no other link, not even to the same site with the same password.
    twin = make(owner, site, password="correct horse")
    visitor.cookies["oo_view"]["path"] = "/"
    assert seen(twin, visitor=visitor)["locked"]
    # Nor this one once the password is another.
    body = {"shows": ALL, "password": "new password"}
    assert send(owner, "put", f"/api/site-links/{link['id']}", body).status_code == 200
    assert seen(link, visitor=visitor)["locked"]


def test_guessing_a_password_soon_stops(owner, site, settings):  # noqa: F811
    settings.SHARED_PASSWORDS_PER_ADDRESS = 3
    link = make(owner, site, password="correct horse")
    at = f"/api/view/{link['token']}/unlock"
    said = [
        Client().post(at, {"password": "a guess"}, content_type="application/json").status_code
        for _ in range(4)
    ]
    assert said == [403, 403, 403, 429]
    # The right one too, or guessing would go on. Someone elsewhere still gets in.
    right = {"password": "correct horse"}
    late = Client().post(at, right, content_type="application/json")
    assert late.status_code == 429 and "tries at the password" in late.content.decode()
    away = Client(REMOTE_ADDR="198.51.100.7")
    assert away.post(at, right, content_type="application/json").status_code == 204


def test_a_link_ends_when_it_is_ended_or_runs_out(owner, site):  # noqa: F811
    link = make(owner, site, ends=(timezone.now() + DAY).isoformat())
    seen(link)
    row = SiteLink.objects.filter(id=link["id"])
    row.update(ends=timezone.now() - timedelta(seconds=1))
    gone = [seen(link, status=404), screen(link, "chart", 404), seen({"token": "x" * 32}, status=404)]
    assert len({said["detail"] for said in gone}) == 1
    # A new date brings it back, at the same address.
    later = {"shows": ALL, "ends": (timezone.now() + DAY).isoformat()}
    assert send(owner, "put", f"/api/site-links/{link['id']}", later).json()["token"] == link["token"]
    seen(link)
    assert send(owner, "delete", f"/api/site-links/{link['id']}").status_code == 204
    for tail in ("", "/screens/chart", "/site-icons"):
        seen(link, tail, 404)
    assert send(owner, "put", f"/api/site-links/{link['id']}", later).status_code == 404
    assert send(owner, "delete", f"/api/site-links/{link['id']}").status_code == 404
    (listed,) = owner.get("/api/site-links").json()
    assert listed["token"] is None and listed["revoked"] and listed["last_used"] and listed["made_by"]
    make(owner, site, 400, ends=(timezone.now() - DAY).isoformat())


def test_what_cannot_be_shown_is_refused_when_it_is_made(owner, site):  # noqa: F811
    query = {"on": "query", "operator": "contains", "value": "gutter"}
    make(owner, site, 400, shows={"screens": ["queries"], "type": "discover"})
    make(owner, site, 400, shows={"screens": ["chart"], "type": "discover", "only": [query]})
    make(owner, site, 400, shows={"screens": ["chart"], "type": "discover", "measures": ["position"]})
    make(owner, site, 400, shows={"screens": ["settings"]})
    make(owner, site, 422, shows={"screens": []})
    make(owner, site, 422, shows={"measures": []})
    make(owner, site, 422, shows={"measures": ["cost"]})
    make(owner, site, 422, shows={"only": [{**query, "value": "  "}]})
    make(owner, site, 422, shows={"only": [{**query, "operator": "matches"}]})
    make(owner, site, 400, password="short")


def test_a_link_never_leads_to_another_site_or_workspace(owner, site):  # noqa: F811
    link = make(owner, site)
    away = Workspace.objects.create(organisation=Workspace.objects.get().organisation, name="Away")
    theirs = Site.objects.create(workspace=away, name="Theirs", home="https://theirs.example/")
    make(owner, str(theirs.id), 404)
    assert owner.get(f"/api/sites/{theirs.id}/links").status_code == 404
    # A row no code makes: this workspace's link, at another's site.
    SiteLink.objects.filter(id=link["id"]).update(site=theirs)
    seen(link, status=404)
    assert owner.get("/api/site-links").json() == []


def test_requests_are_limited_and_kept_out_of_caches_and_logs(owner, site, settings):  # noqa: F811
    link = make(owner, site)
    said = Client().get(f"/api/view/{link['token']}", HTTP_ORIGIN="https://elsewhere.example")
    assert said.headers["Cache-Control"] == "private, no-store"
    assert "Access-Control-Allow-Origin" not in said.headers
    for at in (f"/api/view/{link['token']}/screens/chart?x=1", f"/view/{link['token']}"):
        assert link["token"] not in redact(at)
        assert link["token"] not in Redactor().text(f"see https://example.com{at}") or at.startswith("/api")
    # Another website's page isn't taken for one.
    page = "https://example.com/view/how-to-clean-a-gutter"
    assert Redactor().text(page) == page
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "figures": 3}
    for _ in range(3):
        last = Client().get(f"/api/view/{link['token']}/screens/chart").status_code
    assert last == 429


def test_links_go_with_the_site_and_end_with_the_rest(owner, site):  # noqa: F811
    link = make(owner, site)
    out = StringIO()
    call_command("end_links", stdout=out)
    assert "Ended 1 share link." in out.getvalue()
    seen(link, status=404)
    make(owner, site)
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not SiteLink.objects.exists()


def test_what_can_be_shared_is_said_for_each_kind_of_search(owner, site):  # noqa: F811
    said = owner.get(f"/api/sites/{site}/links").json()
    offered = {t["id"]: [s["id"] for s in t["screens"]] for t in said["types"]}
    assert offered["web"] == list(SCREENS)
    assert "image" in offered and "discover" not in offered
    assert said["countries"][0] == ["aus", "AU"]


def test_a_link_to_fixed_dates_has_no_day_after_them(owner, fake):  # noqa: F811
    """The newest days, which may still change, follow the last final one."""
    connect(owner, fake)
    fake.add(WWW, {**DAYS, D2 + DAY: [(GUIDE, "gutter guard", "aus", 3, 30, 4.0)]})
    fake.final_until = D2
    at = site_for(owner)
    use(owner, at, WWW)
    fetch_newest(owner, at)
    moving = screen(make(owner, at, shows={"range": "all"}), "chart")
    assert moving["changing"]
    fixed = make(owner, at, shows={"range": f"{D2 - DAY}_{D2}", "compare": "none"})
    assert seen(fixed)["period"]["end"] == str(D2)
    assert screen(fixed, "chart")["changing"] == []
    free = make(owner, at, shows={"choose_dates": True})
    assert screen(free, "chart", range=f"{D2 - DAY}_{D2}")["changing"] == []


@pytest.mark.parametrize(
    "stored", [{}, [], {"screens": ["chart"]}, {**ALL, "measures": ["cost"]}, {**ALL, "type": "maps"}]
)
def test_a_link_another_version_kept_opens_nothing_and_can_be_ended(owner, site, stored):  # noqa: F811
    link, fine = make(owner, site), make(owner, site)
    SiteLink.objects.filter(id=link["id"]).update(shows=stored)
    seen(link, status=404)
    screen(link, "chart", 404)
    for at in ("/api/site-links", f"/api/sites/{site}/links"):
        said = owner.get(at).json()
        listed = {row["id"]: row for row in (said if isinstance(said, list) else said["links"])}
        assert listed[link["id"]]["shows"] is None and listed[fine["id"]]["shows"]
    assert send(owner, "delete", f"/api/site-links/{link['id']}").status_code == 204


def test_what_a_visitor_asks_for_has_an_end(owner, site):  # noqa: F811
    link = make(owner, site)
    for asked in ({"q": "a " * 101}, {"page": 2**63}, {"range": "x" * 41}, {"compare": "x" * 41}):
        screen(link, "queries", 422, **asked)
    assert screen(link, "queries", q="a " * 100)["total"] >= 0
    assert screen(link, "queries", page=1_000_000)["rows"] is not None


def test_what_would_not_save_is_refused(owner, site):  # noqa: F811
    part = {"on": "query", "operator": "contains", "value": "a\x00b"}
    make(owner, site, 422, name="a\x00b")
    make(owner, site, 422, shows={"only": [part]})
    make(owner, site, 422, ends="2099-01-01")
    make(owner, site, 422, ends="2099-01-01T00:00:00")
    make(owner, site, 400, ends="9999-12-31T23:59:59-14:00")
    make(owner, site, 400, shows={"screens": ["pages"], "type": "web-ai", "measures": ["position"] * 2})
    make(owner, site, 400, shows={"screens": ["chart"], "type": "discover", "device": "mobile"})


def test_what_is_left_out_is_not_named(owner, site):  # noqa: F811
    only = [
        {"on": "query", "operator": "not_contains", "value": "secret project"},
        {"on": "query", "operator": "not_contains", "value": "other secret"},
        {"on": "page", "operator": "contains", "value": "/guide"},
    ]
    link = make(owner, site, shows={"only": only})
    told = seen(link)
    assert told["only"] == [{**only[0], "value": ""}, only[2]]
    assert "secret" not in json.dumps([told, *(screen(link, name) for name in SCREENS)])
    # Whoever made it still sees it.
    assert owner.get("/api/site-links").json()[0]["shows"]["only"] == only


@pytest.mark.parametrize(
    ("typed", "address"),
    [
        ("/café/", "caf%C3%A9/a"),
        ("/caf%C3%A9/", "café/a"),
        ("caf%C3%A9", "cafe%CC%81"),
        ("École", "%C3%A9cole"),
        ("École", "%E9cole"),
        ("secret project", "secret%20project"),
        ("red shoes", "s?q=red+shoes"),
        ("acme, inc", "s?q=acme%2C%20inc"),
        ("acme's", "acme%27s"),
        ("(acme)", "%28acme%29"),
        ("secret project", "s?q=secret%2520project"),
        ("Secret", "a/SECRET-b"),
        ("café", "caf%C3%A9?ref=%E9"),
        ("café", "caf%C3%A9?q=100%FF"),
        ("secret project", "secret%25252520project"),
        ("secret project", "secret%C2%A0project"),
        ("secret", "sec%E2%80%8Bret"),
        ("c++", "learn-c%2B%2B"),
        ("c++", "c++-book"),
        ("❤️-sale", "%E2%9D%A4-sale"),
        ("❤-sale", "%E2%9D%A4%EF%B8%8F-sale"),
        ("secret", "sec%CD%8Fret"),
        ("secret", "sec%01ret"),
        ("istanbul", "%C4%B0stanbul"),
        ("café", "caf%EF%BC%85C3%EF%BC%85A9"),
        ("naïve", "na%u00efve"),
    ],
)
def test_what_is_left_out_is_found_however_it_is_written(owner, site, typed, address):  # noqa: F811
    guide = SearchAddress.objects.get(address=GUIDE)
    SearchAddress.objects.filter(id=guide.id).update(address=f"{WWW}{address}")
    for operator, listed in (("not_contains", [SHOP]), ("contains", [f"{WWW}{address}"])):
        link = make(owner, site, shows={"only": [{"on": "page", "operator": operator, "value": typed}]})
        assert [row["name"] for row in screen(link, "pages")["rows"]] == listed, operator


def test_a_url_filter_reads_what_is_there_and_leaves_out_more_when_in_doubt(owner, site):  # noqa: F811
    def listed(operator, value, address):
        SearchAddress.objects.filter(id=guide.id).update(address=f"{WWW}{address}")
        # Nothing changes one that came in, so nothing else would tell it to look again.
        _found.clear()
        link = make(owner, site, shows={"only": [{"on": "page", "operator": operator, "value": value}]})
        return f"{WWW}{address}" in [row["name"] for row in screen(link, "pages")["rows"]]

    guide = SearchAddress.objects.get(address=GUIDE)
    # The 20 of a space, and half of an accent.
    for value in ("20", "c3"):
        assert not listed("contains", value, "secret%20plan%C3%A9")
        assert listed("contains", value, f"secret%20plan-{value}")
    for address in ("secret%20%20plan", "secret++plan", "secret%0D%0Aplan"):
        assert not listed("not_contains", "secret plan", address)
    assert not listed("contains", "sınır", "sinir%20x") and not listed("contains", "sinir", "sınır")
    assert not listed("not_contains", "secret plan", "secret  plan")
    # Half of a coded name, and what isn't one.
    for typed in ("münchen", "xn--mnchen", "xn--mnchen-3ya"):
        assert not listed("not_contains", typed, "xn--mnchen-3ya/%20")
        part = Only(on="page", operator="not_contains", value=typed)
        assert has(part, "https://xn--mnchen-3ya.example.com/")
    # Half of a letter's code.
    assert not listed("not_contains", "caf%C3", "caf%C3%A9")
    assert not listed("not_contains", "%E3%81", "%E3%81%82%E3%81%84")
    for odd in ("xn--ib9b", "\x1c", "%00"):
        assert listed("not_contains", odd, "guide-%C3%A9") is not listed("contains", odd, "guide-%C3%A9")


def test_an_address_that_came_in_since_is_left_out_too(owner, site):  # noqa: F811
    link = make(owner, site, shows={"only": [{"on": "page", "operator": "not_contains", "value": "café"}]})
    assert screen(link, "pages")["total"] == 2
    guide = SearchAddress.objects.get(address=GUIDE)
    # Its number is lower than the last there was.
    SearchAddress.objects.create(
        workspace=guide.workspace,
        property=guide.property,
        digest="later",
        id=guide.id - 1000,
        address=f"{WWW}caf%C3%A9",
    )
    PageDay.objects.filter(address=guide).update(address=guide.id - 1000)
    assert [row["name"] for row in screen(link, "pages")["rows"]] == [SHOP]


def test_a_query_left_out_is_found_with_its_accent_either_way():
    for typed, other in (("caf\u00e9", "cafe\u0301"), ("cafe\u0301", "caf\u00e9")):
        (one,) = filters(None, None, [Only(on="query", operator="not_contains", value=typed)])
        assert other in one.values
    (one,) = filters(None, None, [Only(on="query", operator="not_contains", value="50% off")])
    assert one.values == ["50% off"]


def test_those_without_the_password_cannot_keep_out_those_with_it(owner, site, settings):  # noqa: F811
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "figures": 3, "locked": 3}
    link = make(owner, site, password="correct horse")
    at = f"/api/view/{link['token']}/unlock"
    right = {"password": "correct horse"}
    visitor = Client()
    assert visitor.post(at, right, content_type="application/json").status_code == 204
    stranger = [Client().get(f"/api/view/{link['token']}/screens/chart").status_code for _ in range(5)]
    assert stranger[-1] == 429 and set(stranger) == {403, 429}
    seen(link, "/screens/chart", visitor=visitor)
    # Nor someone about to give it, elsewhere.
    away = Client(REMOTE_ADDR="198.51.100.7")
    assert away.post(at, right, content_type="application/json").status_code == 204


def test_a_right_password_is_not_a_guess(owner, site, settings):  # noqa: F811
    settings.SHARED_PASSWORDS_PER_ADDRESS = 2
    link = make(owner, site, password="correct horse")
    for _ in range(4):
        said = Client().post(
            f"/api/view/{link['token']}/unlock",
            {"password": "correct horse"},
            content_type="application/json",
        )
        assert said.status_code == 204
    kept = json.dumps(signing.loads(said.cookies["oo_view"].value, salt="sharing.gate"))
    assert link["id"] not in kept


def test_a_kind_of_search_with_no_figures_left_is_still_offered(owner, site):  # noqa: F811
    link = make(owner, site, shows={"screens": ["chart"], "type": "news"})
    types = [t["id"] for t in owner.get(f"/api/sites/{site}/links").json()["types"]]
    assert "news" in types and len(types) == len(set(types)) and link["shows"]["type"] == "news"


def test_the_calendar_marks_the_days_of_its_own_kind_of_search(owner, site):  # noqa: F811
    web = seen(make(owner, site, shows={"choose_dates": True}))["dates"]["empty"]
    image = {"choose_dates": True, "type": "image"}
    assert seen(make(owner, site, shows=image))["dates"]["empty"] != web


def test_dates_that_never_came_in_are_unknown_and_not_0(owner, fake):  # noqa: F811
    connect(owner, fake)
    # Leave room for a gap even when the latest import looks back 31 days.
    older = BEFORE - DAY * 7
    fake.add(WWW, {FIRST: DAYS[FIRST], older: DAYS[BEFORE], D2: DAYS[D2]})
    at = site_for(owner)
    use(owner, at, WWW)
    fetch(owner, at, 3)
    Property.objects.update(unbroken_since=None)
    then = datetime.combine(older + DAY * 3, clock(20), UTC)
    SearchPart.objects.filter(kind="total", day__lte=older).update(imported=then)
    gone = sorted(asked_never(at, "web"))
    unknown = f"{gone[0]}_{gone[-1]}"
    known = f"{D2 - (gone[-1] - gone[0])}_{D2}"
    beside = make(owner, at, shows={"range": known, "compare": unknown})
    said = screen(beside, "chart")
    assert said["now"]["clicks"] and said["before"] is None and said["notes"]
    assert all(row["before"] is None for row in screen(beside, "queries")["rows"])
    own = make(owner, at, shows={"range": unknown, "compare": known})
    for name in SCREENS:
        said = screen(own, name)
        assert said["absent"] and not said.get("rows") and not said.get("now"), name
