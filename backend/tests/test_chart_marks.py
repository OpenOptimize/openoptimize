"""Notes and sends on a site's charts, and the Changes list: docs/decisions/0170."""

from datetime import UTC, datetime, timedelta

import pytest
from django.utils import timezone

from accounts.models import Workspace
from briefs.models import Brief, Draft
from changes import updates
from changes.models import Note, NotePage
from publishing.models import Publication, PublishAttempt, PublishConnection
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def no_updates(monkeypatch):
    """Google's own updates are in every site's list, and are tested by themselves."""
    monkeypatch.setattr(updates, "KNOWN", ())


DAYS = {"start": "2026-11-01", "end": "2026-11-30"}


def add(client, site, status=201, **note):
    said = send(
        client, "post", f"/api/sites/{site['id']}/notes", {"text": "New menu", "start": "2026-11-10"} | note
    )
    assert said.status_code == status, said.content
    return said.json()


def marks(client, site, **asked):
    said = client.get(f"/api/sites/{site['id']}/marks", DAYS | asked)
    assert said.status_code == 200, said.content
    return said.json()["marks"]


def changes(client, site, **asked):
    said = client.get(f"/api/sites/{site['id']}/changes", asked)
    assert said.status_code == 200, said.content
    return said.json()


# --- notes ----------------------------------------------------------------------------------


def test_a_note_is_on_the_days_it_covers(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    add(client, site, text="  Moved to\n a new theme ", start="2026-10-30", end="2026-11-02")
    add(client, site, text="Before", start="2026-10-01")
    add(client, site, text="After", start="2026-12-01")
    [only] = marks(client, site)
    assert (only["title"], only["start"], only["end"]) == ("Moved to a new theme", "2026-10-30", "2026-11-02")
    assert only["whole_site"] and only["pages"] == [] and only["by"]


def test_a_note_about_pages_is_on_theirs_and_one_about_the_site_on_every(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    flights, hotels, cars = (by_path(f"/au/{name}") for name in ("flights", "hotels", "cars"))
    add(client, site, text="Two pages", pages=[str(flights.id), str(hotels.id)])
    add(client, site, text="All of it")
    assert {m["title"] for m in marks(client, site)} == {"Two pages", "All of it"}
    assert {m["title"] for m in marks(client, site, page=str(hotels.id))} == {"Two pages", "All of it"}
    assert {m["title"] for m in marks(client, site, page=str(cars.id))} == {"All of it"}
    two = next(m for m in marks(client, site) if m["title"] == "Two pages")
    assert [p["address"] for p in two["pages"]] == [flights.address, hotels.address]


def test_a_note_follows_its_page_to_a_new_address_and_back(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    old, new = by_path("/au/flights"), by_path("/au/hotels")
    add(client, site, pages=[str(old.id)])
    PageUrl.objects.filter(page=old).update(page=new)
    assert [p["id"] for p in marks(client, site)[0]["pages"]] == [str(new.id)]
    assert len(marks(client, site, page=str(new.id))) == 1
    PageUrl.objects.filter(key="example.com/au/flights").update(page=old)
    assert marks(client, site, page=str(new.id)) == []


def test_a_note_can_be_changed_and_deleted_by_whoever_can_write(fixture_site, place):  # noqa: F811
    client, site, _, _ = fixture_site
    flights, cars = by_path("/au/flights"), by_path("/au/cars")
    note = add(client, site, pages=[str(flights.id)])
    member = _login("mel@example.com")
    at = f"/api/sites/{site['id']}/notes/{note['id']}"
    # The page has left the site since, and stays on its note.
    SitePage.objects.filter(page=flights).delete()
    body = {
        "text": "Both",
        "start": "2026-11-11",
        "end": "2026-11-12",
        "pages": [str(flights.id), str(cars.id)],
    }
    said = send(member, "put", at, body)
    assert said.status_code == 200, said.content
    assert {p["id"] for p in said.json()["pages"]} == {str(flights.id), str(cars.id)}
    assert (said.json()["start"], said.json()["title"]) == ("2026-11-11", "Both")
    said = send(member, "put", at, {"text": "Site", "start": "2026-11-11"})
    assert said.json()["whole_site"] and not NotePage.objects.exists()
    assert send(member, "delete", at).status_code == 204
    assert send(member, "delete", at).status_code == 404
    assert not Note.objects.exists()


@pytest.mark.parametrize(
    "wrong",
    [
        {"text": "   "},
        {"end": "2026-11-09"},
        {"pages": []},
        {"pages": ["00000000-0000-0000-0000-000000000000"]},
    ],
)
def test_a_note_that_makes_no_sense_is_refused(fixture_site, wrong):  # noqa: F811
    client, site, _, _ = fixture_site
    add(client, site, status=400, **wrong)
    assert not Note.objects.exists()


def test_who_sees_and_writes(fixture_site, place):  # noqa: F811
    client, site, _, _ = fixture_site
    note = add(client, site)
    viewer, guest = _login("vic@example.com"), _login("gus@example.com")
    assert len(marks(viewer, site)) == 1
    add(viewer, site, status=403)
    assert send(viewer, "delete", f"/api/sites/{site['id']}/notes/{note['id']}").status_code == 403
    for path in ("marks?start=2026-11-01&end=2026-11-30", "changes", "page-names"):
        assert guest.get(f"/api/sites/{site['id']}/{path}").status_code == 403


def test_another_workspaces_notes_stay_there(fixture_site, place):  # noqa: F811
    client, site, _, _ = fixture_site
    b = Workspace.objects.get(name="Workspace B")
    theirs = Site.objects.create(workspace=b, name="B", home="https://example.com/")
    Note.objects.create(workspace=b, site=theirs, start="2026-11-10", end="2026-11-10", text="Theirs")
    page = Page.objects.create(
        workspace=b, address="https://example.com/b", first_seen=timezone.now(), last_seen=timezone.now()
    )
    assert marks(client, site) == []
    assert client.get(f"/api/sites/{theirs.id}/changes").status_code == 404
    add(client, {"id": theirs.id}, status=404)
    add(client, site, status=400, pages=[str(page.id)])


def test_a_site_deleted_takes_its_notes(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    other = make_site(client, name="Another", home="https://example.org/")
    add(client, site, pages=[str(by_path("/au/cars").id)])
    add(client, other, text="Stays")
    assert send(client, "delete", f"/api/sites/{site['id']}").status_code == 204
    assert [n.text for n in Note.objects.all()] == ["Stays"] and not NotePage.objects.exists()


# --- sends ----------------------------------------------------------------------------------


@pytest.fixture
def post(fixture_site):  # noqa: F811
    """Makes sends of one draft to the site's WordPress, as they are left in the history."""
    client, site, _, _ = fixture_site
    workspace = Workspace.objects.get(name="My workspace")
    connection = PublishConnection.objects.create(
        workspace=workspace,
        site_id=site["id"],
        name="Live",
        rest_root="https://example.com/wp-json/",
        password="secret",
    )

    def make(*sends, link="https://example.com/au/flights"):
        brief = Brief.objects.create(workspace=workspace, keyword="flights", country="AU")
        Draft.objects.create(workspace=workspace, brief=brief)
        publication = Publication.objects.create(workspace=workspace, brief=brief, connection=connection)
        for action, status, at, *more in sends:
            fields = {
                "post_id": 7,
                "sent": {"score": 71.5, "revision": 4, "date_gmt": ""},
                **(more[0] if more else {}),
            }
            PublishAttempt.objects.create(
                workspace=workspace,
                publication=publication,
                connection=connection,
                action=action,
                status=status,
                post_status=status,
                post_link=link,
                finished=at,
                **fields,
            )
        return brief

    return client, site, make


def at(day: int, hour: int = 20) -> datetime:
    return datetime(2026, 11, day, hour, tzinfo=UTC)


def told(found):
    return sorted((m["start"], m["title"]) for m in found)


def test_a_send_marks_the_day_readers_saw_it(post):
    client, site, make = post
    brief = make(("create", "draft", at(2)), ("update", "publish", at(5)), ("update", "publish", at(9)))
    found = marks(client, site)
    assert told(found) == [("2026-11-05", "Published"), ("2026-11-09", "Updated")]
    assert {(m["brief"], m["score"], m["revision"]) for m in found} == {(str(brief.id), 71.5, 4)}
    page = by_path("/au/flights")
    assert found[0]["pages"] == [{"id": str(page.id), "title": page.title, "address": page.address}]
    assert len(marks(client, site, page=str(page.id))) == 2
    assert marks(client, site, page=str(by_path("/au/cars").id)) == []
    # The day before the first one asked for still says it was there already.
    assert told(marks(client, site, start="2026-11-08")) == [("2026-11-09", "Updated")]


def test_a_page_that_was_there_before_the_draft_was_only_updated(post):
    client, site, make = post
    make(("update", "publish", at(5)))
    assert told(marks(client, site)) == [("2026-11-05", "Updated")]


def test_what_readers_never_saw_is_not_marked(post):
    client, site, make = post
    failed = {"error": "WordPress refused it.", "post_id": None}
    make(
        ("create", "draft", at(2)),
        ("create", "publish", at(3), failed),
        ("update", "publish", at(4), {"asked": "edited"}),
    )
    make(("create", "publish", at(5)), link="https://staging.example.net/au/flights")
    make(("create", "private", at(6)))
    assert marks(client, site) == []


def test_a_day_is_the_one_google_counts_it_in(post):
    client, site, make = post
    # Three in the morning in London is still the evening before in California.
    make(("create", "publish", at(6, 3)))
    assert told(marks(client, site)) == [("2026-11-05", "Published")]
    assert marks(client, site, start="2026-11-06") == []


def test_a_scheduled_page_is_marked_when_it_went_live(post):
    client, site, make = post
    due = {"sent": {"date_gmt": at(20).isoformat(), "score": None, "revision": 1}}
    make(("create", "future", at(2), due))
    assert told(marks(client, site, start="2026-11-15")) == [("2026-11-20", "Published")]
    # Taken back to a draft before then, it never did.
    make(("create", "future", at(2), due), ("update", "draft", at(10)), link="https://example.com/au/cars")
    assert told(marks(client, site)) == [("2026-11-20", "Published")]
    later = timezone.now() + timedelta(days=30)
    make(("create", "future", at(3), {"sent": {"date_gmt": later.isoformat()}}))
    assert len(changes(client, site)["rows"]) == 1


def test_a_scheduled_page_is_marked_at_the_address_it_went_live_on(post):
    client, site, make = post
    flights = by_path("/au/flights")
    plain = "https://example.com/?p=7"
    # WordPress links to a scheduled post by its number.
    left = {"post_due": at(20), "post_address": flights.address}
    make(("create", "future", at(2), left), link=plain)
    [told_now] = marks(client, site, page=str(flights.id))
    assert (told_now["start"], told_now["pages"][0]["id"]) == ("2026-11-20", str(flights.id))
    # From before that was kept, by the link it was given since.
    PublishAttempt.objects.update(post_due=None, post_address="", sent={"date_gmt": at(20).isoformat()})
    Publication.objects.update(post_id=7, post_link=flights.address)
    assert len(marks(client, site, page=str(flights.id))) == 1


def test_a_page_already_scheduled_keeps_its_time_when_sent_again(post):
    client, site, make = post
    due = {"sent": {"date_gmt": at(20).isoformat(), "score": None, "revision": 1}}
    make(("create", "future", at(2), due), ("update", "future", at(4)))
    assert told(marks(client, site)) == [("2026-11-20", "Published")]


def test_published_or_updated_goes_by_what_the_page_was(post):
    client, site, make = post
    # A draft already in WordPress, published from here.
    make(("update", "publish", at(5), {"post_was": "draft"}))
    # A draft from here, published by hand there, then updated from here.
    make(("create", "draft", at(2)), ("update", "publish", at(9), {"post_was": "publish"}))
    assert told(marks(client, site)) == [("2026-11-05", "Published"), ("2026-11-09", "Updated")]


def test_someone_who_only_reads_is_not_told_who_sent_it(post, place):  # noqa: F811
    client, site, make = post
    make(("create", "publish", at(5)))
    vic = _login("vic@example.com")
    assert marks(client, site)[0]["score"] == 71.5
    for [seen] in (marks(vic, site), changes(vic, site)["rows"]):
        assert (seen["by"], seen["score"], seen["revision"]) == ("", None, None)


# --- the list -------------------------------------------------------------------------------


def test_the_list_has_everything_newest_first(post, monkeypatch):
    client, site, make = post
    make(("create", "publish", at(5)))
    add(client, site, text="Old", start="2026-10-01")
    add(client, site, text="New", start="2026-11-20")
    said = changes(client, site)
    assert [r["title"] for r in said["rows"]] == ["New", "Published", "Old"]
    assert said["kinds"] == {"note": 2, "send": 1, "update": 0, "page": 0, "test": 0, "move": 0}
    assert [r["title"] for r in changes(client, site, kind="send")["rows"]] == ["Published"]
    monkeypatch.setattr("changes.api.PAGE_SIZE", 2)
    last = changes(client, site, page=9)
    assert (last["page"], [r["title"] for r in last["rows"]]) == (2, ["Old"])


def test_pages_can_be_looked_for_by_title_or_address(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    Page.objects.filter(id=by_path("/au/cars").id).update(title="Hire a van")
    path = f"/api/sites/{site['id']}/page-names"
    assert len(client.get(path).json()) == 3
    assert [p["address"] for p in client.get(path, {"q": "VAN"}).json()] == ["https://example.com/au/cars"]
    assert [p["title"] for p in client.get(path, {"q": "/au/cars"}).json()] == ["Hire a van"]
    Page.objects.filter(id=by_path("/au/cars").id).update(title="", h1="Our vans")
    assert [p["title"] for p in client.get(path, {"q": "our van"}).json()] == ["Our vans"]
    # Left out of the Pages list, so it isn't offered here.
    Page.objects.filter(id=by_path("/au/cars").id).update(excluded=True)
    assert client.get(path, {"q": "van"}).json() == []
