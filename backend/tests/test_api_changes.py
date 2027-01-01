"""What changed on a site, through the public API (docs/decisions/0175). Every page and figure is
made up. Nothing is fetched."""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.models import Membership, User, WorkspaceAccess
from changes import marks, updates
from changes.models import SeoTest, UpdateFeed
from changes.pagelog import FIELDS
from publicapi.changes import What
from publicapi.models import ApiToken
from sites.models import Site

from .helpers import send
from .test_chart_marks import at, post  # noqa: F401 - a fixture
from .test_moves import join, moves, undo
from .test_page_log import ok
from .test_search_console import D3, fake  # noqa: F401 - a fixture
from .test_seo_tests import CHANGED, figured, start  # noqa: F401 - a fixture
from .test_site_index import (  # noqa: F401 - fixtures
    CARS,
    fixture_site,
    place,
    read,
    site_web,
    web,
)

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def no_updates(monkeypatch):
    monkeypatch.setattr(updates, "KNOWN", ())


def maker() -> User:
    return User.objects.get(email="sam@example.com")


def agent(client):
    """Read as an agent does: with a token and no session."""
    _token, secret = ApiToken.issue(Site.objects.first().workspace, "agent", maker())

    def get(site: str, path: str, status: int = 200, **query):
        head = {"Authorization": f"Bearer {secret}"}
        said = client.get(f"/api/v1/sites/{site}/{path}", query, headers=head)
        assert said.status_code == status, said.content
        return said.json()

    return get


def note(client, site: str, text: str, day: str, **more) -> None:
    said = send(client, "post", f"/api/sites/{site}/notes", {"text": text, "start": day, **more})
    assert said.status_code == 201, said.content


def test_every_field_of_the_page_log_has_a_name_here():
    assert set(What.__args__) == set(FIELDS)


def test_changes_are_listed_by_kind_day_and_page(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site, get = made["id"], agent(client)
    assert "None of this site's pages have been read" in get(site, "changes")["notes"][0]
    read(client, made)
    replies["/au/flights"] = ok(CARS)
    read(client, made)
    note(client, site, "New menu", "2026-11-01")
    found = client.get(f"/api/sites/{site}/page-names", {"q": "/au/hotels"}).json()
    note(client, site, "New prices", "2026-11-03", pages=[found[0]["id"]])

    said = get(site, "changes")
    assert said["total"] == 3 and {row["kind"] for row in said["items"]} == {"note", "page"}
    assert "some time between" in said["notes"][0]
    only = get(site, "changes", kind=["note"], page_size=1, page=2)
    assert [row["title"] for row in only["items"]] == ["New menu"]
    assert only["total"] == 2 and only["notes"] == []
    get(site, "changes", 400, start="2026-11-05", end="2026-11-01")
    get(site, "page-changes", 422, page=10**20)
    assert only["items"][0]["whole_site"] is True and only["items"][0]["pages"] == []
    late = get(site, "changes", kind=["note"], start="2026-11-02", end="2026-11-30")
    assert [row["title"] for row in late["items"]] == ["New prices"]
    assert late["items"][0]["pages"][0]["address"] == "https://example.com/au/hotels"
    # About the page, and about the whole site.
    about = get(site, "changes", kind=["note"], address="/au/flights")
    assert [row["title"] for row in about["items"]] == ["New menu"]
    get(site, "changes", 404, address="/au/nowhere")
    get(site, "changes", 422, kind=["nonsense"])
    get(site, "changes", 422, start="26-1-1")


def test_a_page_change_says_what_was_there_and_what_is(fixture_site):  # noqa: F811
    client, made, _, replies = fixture_site
    site, get = made["id"], agent(client)
    read(client, made)
    replies["/au/flights"] = ok(CARS)
    read(client, made)
    [row] = get(site, "page-changes", address="https://example.com/au/flights")["items"]
    assert "title" in row["changed"] and row["since"] < row["found"]
    assert get(site, "page-changes", what="title")["total"] == 1
    assert get(site, "page-changes", what="canonical")["total"] == 0
    whole = get(site, f"page-changes/{row['id']}")
    assert whole["was"]["title"] != whole["now"]["title"] and whole["now"]["text"]
    get(site, f"page-changes/{made['id']}", 404)


def test_a_page_that_moved_answers_to_both_addresses(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    site, get = made["id"], agent(client)
    read(client, made)
    join(client, site, ("/au/flights", "/au/hotels"), day="2026-11-05")
    for address in ("/au/flights", "/au/hotels"):
        [row] = get(site, "moves", address=address)["items"]
        assert row["old"].endswith("/au/flights") and row["page"]["address"].endswith("/au/hotels")
        assert (row["how"], row["day"], row["apart"]) == ("person", "2026-11-05", False)
    undo(client, site, moves(client, site)[0])
    assert get(site, "moves")["items"][0]["apart"] is True
    assert get(site, "moves", address="/au/flights")["items"] == []


def test_a_test_and_the_updates_come_with_what_to_know(figured, settings):  # noqa: F811
    owner, site, pages = figured
    get = agent(owner)
    test = start(owner, site, pages=[str(pages[0].id)])
    [row] = get(site, "seo-tests")["items"]
    assert row["id"] == test["id"] and row["over"] and row["changed"] == CHANGED.isoformat()
    found = get(site, f"seo-tests/{test['id']}")
    assert found["state"] == "up" and 0 < found["low"] < found["high"]
    assert found["pages"][0]["page"]["address"] == pages[0].address
    assert "one test in twenty" in found["notes"][0].lower() and "8 of the similar" in found["notes"][1]
    early = start(owner, site, pages=[str(pages[0].id)], changed=(D3 - timedelta(days=2)).isoformat())
    assert get(site, f"seo-tests/{early['id']}")["state"] == "early"

    settings.SEARCH_UPDATES = True
    UpdateFeed.objects.all().delete()
    assert "hasn't been read yet" in get(site, "search-updates")["notes"][1]
    settings.SEARCH_UPDATES = False
    assert "doesn't read" in get(site, "search-updates")["notes"][1]


def test_a_token_sees_no_more_than_its_maker_does_now(figured):  # noqa: F811
    owner, site, pages = figured
    get = agent(owner)
    test = start(owner, site, pages=[str(pages[0].id)])
    seat = Membership.objects.get(user=maker())
    WorkspaceAccess.objects.create(
        workspace=pages[0].workspace, membership=seat, role=WorkspaceAccess.Role.MEMBER
    )
    Membership.objects.filter(id=seat.id).update(role=Membership.Role.MEMBER)
    assert get(site, "changes")["total"] == 1 == get(site, "seo-tests")["total"]
    # Worked out from Search Console figures.
    get(site, f"seo-tests/{test['id']}", 403)
    get(site, "search-updates", 403)
    # Someone who only reads isn't told a send's score or revision, in either list.
    SeoTest.objects.filter(id=test["id"]).update(score=71.5, score_before=40.0, revision=4)
    assert get(site, "seo-tests")["items"][0]["score"] == 71.5
    WorkspaceAccess.objects.filter(membership=seat).update(role=WorkspaceAccess.Role.VIEWER)
    [seen] = get(site, "seo-tests")["items"]
    assert (seen["id"], seen["score"], seen["score_before"]) == (test["id"], None, None)
    assert "revision" not in seen or seen["revision"] is None


def test_many_moves_in_a_day_are_not_the_whole_site(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    pairs = [{"old": f"/au/old-{n}", "new": "/au/hotels"} for n in range(4)]
    said = send(client, "post", f"/api/sites/{made['id']}/moves", {"moves": pairs, "day": "2026-11-02"})
    assert said.json()["joined"] == 4
    found = agent(client)(made["id"], "changes", kind=["move"])
    [row] = found["items"]
    assert (row["title"], row["whole_site"], row["pages"]) == ("4 pages moved", False, [])
    assert "first seen" in found["notes"][0]


def test_a_part_of_the_changes_is_what_the_whole_has_there(post, fixture_site):  # noqa: F811
    client, made, make = post
    site, replies = made["id"], fixture_site[3]
    read(client, made)
    replies["/au/flights"] = ok(CARS)
    read(client, made)
    names = client.get(f"/api/sites/{site}/page-names").json()
    ids = {name["address"].rsplit("/", 1)[-1]: name["id"] for name in names}
    for n in range(1, 8):
        # Several on one day, about the site, this page or another.
        about = [{}, {"pages": [ids["flights"]]}, {"pages": [ids["hotels"]]}][n % 3]
        note(client, site, f"Note {n}", f"2026-11-0{n // 2 + 1}", **about)
    start(client, site, pages=[ids["flights"]])
    start(client, site, pages=[ids["hotels"]])
    make(("create", "publish", at(2)), ("update", "publish", at(9)))
    join(client, site, ("/au/hotels", "/au/cars"))
    row = Site.objects.get(id=site)
    for page in (None, ids["flights"], ids["cars"]):
        for kinds in (None, ["note"], ["test", "send"], ["move", "page"]):
            asked = marks.Asked(row.workspace, row, page=page)
            whole = marks.find(asked, kinds)
            assert whole or kinds
            for size in (1, 2, 5, 50):
                got = [marks.part(asked, n, size, kinds=kinds) for n in range(1, len(whole) // size + 2)]
                assert [mark for part in got for mark in part.marks] == whole
                assert {part.total for part in got} == {len(whole)}


def test_one_row_does_not_read_every_note_and_test(fixture_site):  # noqa: F811
    client, made, _, _ = fixture_site
    site, get = made["id"], agent(client)
    read(client, made)
    page = client.get(f"/api/sites/{site}/page-names", {"q": "/au/hotels"}).json()[0]["id"]
    for n in range(1, 7):
        note(client, site, f"Note {n}", f"2026-11-0{n}", pages=[page])
        start(client, site, pages=[page], changed=f"2026-10-0{n}")
    for path, table, more in (
        ("changes", "changes_notepage", {"kind": ["note"]}),
        ("seo-tests", "changes_seotestpage", {}),
    ):
        with CaptureQueriesContext(
            connection,
        ) as asked:
            said = get(site, path, page_size=1, **more)
        assert (len(said["items"]), said["total"]) == (1, 6)
        [about] = [q["sql"] for q in asked if f'FROM "{table}"' in q["sql"]]
        assert about.count("::uuid") == 2, about
