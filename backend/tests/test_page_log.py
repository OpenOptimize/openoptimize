"""How a page changed from one read to the next, and reading a site again every week
(docs/decisions/0172). Every page is made up and served by a stub: nothing is fetched or paid for."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from django.test import Client
from django.utils import timezone

from briefs import jobs, schedules
from briefs.models import Job, Schedule
from changes import rereading
from changes.models import PageVersion
from engine import fetch, pagefacts, pagerecord
from googledata import importing
from sites import indexing
from sites.models import Page, Site

from .helpers import send
from .test_site_index import (  # noqa: F401 - fixtures
    FLIGHTS,
    HOTELS,
    HTML,
    asked,
    by_path,
    fixture_site,
    place,
    read,
    site_web,
    web,
)

pytestmark = pytest.mark.django_db(transaction=True)


def ok(html: str, **headers) -> httpx.Response:
    return httpx.Response(200, headers={**HTML, **headers}, text=html)


def changes(client, site: dict, **query) -> list[dict]:
    response = client.get(f"/api/sites/{site['id']}/page-changes", query)
    assert response.status_code == 200, response.content
    return response.json()["rows"]


def of(path: str) -> list[list[str]]:
    rows = PageVersion.objects.filter(page__address=f"https://example.com{path}")
    return [v.changed for v in rows.order_by("found")]


def every_week(site: dict) -> None:
    """The site's turn comes, and everything it queues runs."""
    Schedule.objects.filter(kind=rereading.JOB_KIND, subject=site["id"]).update(due=timezone.now())
    schedules.tick()
    while jobs.run_next(("reread_site", "index_site")):
        pass


def test_the_first_read_is_only_something_to_compare_with(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    assert PageVersion.objects.count() == 3
    assert changes(client, site) == []
    assert client.get(f"/api/sites/{site['id']}/page-changes").json()["recorded"] == 3


def test_reading_the_same_page_again_keeps_one_version(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    first = PageVersion.objects.get(page=by_path("/au/hotels"))
    read(client, site)
    again = PageVersion.objects.get(page=by_path("/au/hotels"))
    assert again.id == first.id and again.found == first.found and again.seen > first.seen


def test_each_part_that_changed_is_named_and_shown_before_and_after(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    head = '<meta name="description" content="Old words"><meta name="robots" content="index, follow">'
    replies["/au/hotels"] = ok(HOTELS.replace("</head>", head + "</head>"))
    read(client, site)
    new = HOTELS.replace("Bali hotels | Example", "Bali hotels and villas | Example")
    new = new.replace("Villas in Ubud", "Where to stay in Ubud").replace("sit on the sand", "face the sea")
    head = (
        '<meta name="description" content="New words"><meta name="robots" content="NOINDEX,follow">'
        '<link rel="canonical" href="/au/hotels">'
    )
    replies["/au/hotels"] = ok(new.replace("</head>", head + "</head>"))
    read(client, site)
    [row] = changes(client, site)
    assert row["changed"] == ["title", "description", "headings", "text", "canonical", "robots"]
    assert row["page"]["address"] == "https://example.com/au/hotels" and row["since"] <= row["found"]
    said = client.get(f"/api/sites/{site['id']}/page-changes/{row['id']}").json()
    was, now = said["was"], said["now"]
    assert (was["title"], now["title"]) == ("Bali hotels | Example", "Bali hotels and villas | Example")
    assert (was["description"], now["description"]) == ("Old words", "New words")
    assert (was["robots"], now["robots"]) == ("follow, index", "follow, noindex")
    assert (was["canonical"], now["canonical"]) == ("", "https://example.com/au/hotels")
    assert [2, "Villas in Ubud"] in was["headings"] and [2, "Where to stay in Ubud"] in now["headings"]
    assert "sit on the sand" in was["text"] and "face the sea" in now["text"]
    assert changes(client, site, what="title") and not changes(client, site, what="links")


def test_a_menu_link_is_no_change_and_a_link_in_the_text_is(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    replies["/au/hotels"] = ok(HOTELS.replace("Flights to Bali</a>", 'Flights</a><a href="/au/new">New</a>'))
    read(client, site)
    assert changes(client, site) == []
    replies["/au/hotels"] = ok(HOTELS.replace("rice terraces", '<a href="/au/rice">rice terraces</a>'))
    read(client, site)
    [row] = changes(client, site)
    assert row["changed"] == ["links"]
    said = client.get(f"/api/sites/{site['id']}/page-changes/{row['id']}").json()
    assert (said["was"]["links"], said["now"]["links"]) == (
        [],
        [["https://example.com/au/rice", "rice terraces"]],
    )


def test_a_page_that_goes_and_comes_back_is_compared_with_what_it_last_said(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    replies["/au/hotels"] = httpx.Response(404)
    read(client, site)
    replies["/au/hotels"] = ok(HOTELS)
    read(client, site)
    assert of("/au/hotels") == [[], ["status"], ["status"]]
    [back, gone] = changes(client, site)
    assert (gone["status"], back["status"], gone["words"]) == (404, 200, None)


def test_a_server_that_fails_says_nothing_about_the_page(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    for answer in (httpx.Response(500), httpx.Response(403)):
        replies["/au/hotels"] = answer
        read(client, site)
    assert of("/au/hotels") == [[]]


def test_a_redirect_is_kept_after_the_page_leaves_the_list(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    replies["/au/hotels"] = httpx.Response(301, headers={"location": "https://example.com/au/cars"})
    read(client, site)
    [row] = changes(client, site)
    assert row["changed"] == ["redirect"] and row["redirect"] == "https://example.com/au/cars"
    # What it leads to is not taken for what it says.
    assert row["words"] is None


def test_a_page_that_moves_keeps_one_record(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    replies["/au/hotels"] = httpx.Response(301, headers={"location": "https://example.com/au/stay"})
    replies["/au/stay"] = ok(HOTELS)
    read(client, site)
    [row] = changes(client, site)
    assert row["changed"] == ["address"] and row["page"]["address"] == "https://example.com/au/stay"


def test_robots_txt_turning_the_reader_away_is_a_change(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    replies["/robots.txt"] = httpx.Response(200, text="User-agent: *\nDisallow: /au/hotels")
    read(client, site)
    [row] = changes(client, site)
    assert row["changed"] == ["blocked"] and row["blocked"] is True and row["status"] is None


def test_what_one_side_doesnt_know_is_no_difference(fixture_site, monkeypatch):  # noqa: F811
    """After the rules for what is taken from a page change, and when a page is had another way."""
    client, site, _, replies = fixture_site
    read(client, site)
    monkeypatch.setattr(pagerecord, "VERSION", pagerecord.VERSION + 1)
    replies["/au/hotels"] = ok(HOTELS.replace("rice terraces", "green terraces"))
    read(client, site)
    assert of("/au/hotels") == [[], []] and of("/au/flights") == [[], []]
    # From here the same rules hold again.
    replies["/au/hotels"] = ok(HOTELS)
    read(client, site)
    assert of("/au/hotels") == [[], [], ["text"]]


def test_a_page_read_before_this_existed_is_read_in_full_once(fixture_site):  # noqa: F811
    client, site, requests, replies = fixture_site
    read(client, site)
    PageVersion.objects.all().delete()

    async def flights(request):
        if "if-none-match" in request.headers:
            return httpx.Response(304)
        return httpx.Response(
            200, headers={**HTML, "etag": '"f1"'}, stream=httpx.ByteStream(FLIGHTS.encode())
        )

    replies["/au/flights"] = flights
    read(client, site)
    assert PageVersion.objects.filter(page=by_path("/au/flights"), text__contains="Dry season").exists()
    read(client, site)
    assert of("/au/flights") == [[]]


def test_a_day_has_one_mark_and_a_page_its_own(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    for path, html in (("/au/hotels", HOTELS), ("/au/flights", FLIGHTS)):
        replies[path] = ok(html.replace(" | Example", " | Sample"))
    read(client, site)
    url = f"/api/sites/{site['id']}/marks"
    [mark] = [m for m in client.get(url).json()["marks"] if m["kind"] == "page"]
    assert mark["title"] == "2 pages changed" and len(mark["pages"]) == 2
    of_page = client.get(url, {"page": by_path("/au/hotels").id}).json()["marks"]
    [own] = [m for m in of_page if m["kind"] == "page"]
    assert own["title"] == "Title changed"
    listed = client.get(f"/api/sites/{site['id']}/changes", {"kind": "page"}).json()
    assert listed["kinds"]["page"] == 1 == listed["total"]


# --- reading them again -----------------------------------------------------------------


def test_a_site_is_read_again_every_week_once_someone_has_read_it(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    url = f"/api/sites/{site['id']}/rereading"
    before = client.get(url).json()
    assert (before["on"], before["ready"], before["next"]) == (False, False, None)
    assert send(client, "put", url, {"on": True}).status_code == 400
    read(client, site)
    after = client.get(url).json()
    assert (after["on"], after["pages"], after["paid"]) == (True, 3, 0)
    assert after["next"] <= (timezone.now() + timedelta(days=7)).isoformat()
    replies["/au/hotels"] = ok(HOTELS.replace("rice terraces", "green terraces"))
    every_week(site)
    [row] = changes(client, site)
    assert row["changed"] == ["text"]
    # A round doesn't turn it on or off, and the next one is a week on.
    assert Schedule.objects.get(kind=rereading.JOB_KIND).due > timezone.now()


def test_turned_off_it_stays_off_when_someone_reads_the_site(fixture_site):  # noqa: F811
    client, site, requests, _ = fixture_site
    read(client, site)
    url = f"/api/sites/{site['id']}/rereading"
    assert send(client, "put", url, {"on": False}).json()["on"] is False
    read(client, site)
    assert client.get(url).json()["on"] is False
    had = asked(requests, "/au/hotels")
    every_week(site)
    assert asked(requests, "/au/hotels") == had


def test_a_round_never_pays_and_never_loses_a_page_it_couldnt_get(fixture_site, monkeypatch):  # noqa: F811
    client, site, requests, replies = fixture_site
    paid = []

    def read_paid(url, error, before_paying):
        before_paying()
        paid.append(url)
        return fetch.Fetched(url, HOTELS, "firecrawl", None, final_url=url, charge="paid")

    monkeypatch.setattr(fetch, "read_paid", read_paid)
    replies["/au/hotels"] = httpx.Response(403)
    read(client, site)
    assert paid == ["https://example.com/au/hotels"]
    held = by_path("/au/cars").text
    replies["/au/cars"] = httpx.Response(403)
    said = client.get(f"/api/sites/{site['id']}/rereading").json()
    assert (said["pages"], said["paid"]) == (2, 1)
    had = asked(requests, "/au/hotels")
    every_week(site)
    assert len(paid) == 1
    # One only a paid read gets isn't asked for, and one turned away this time is left as it was.
    assert asked(requests, "/au/hotels") == had
    for path in ("/au/hotels", "/au/cars"):
        page = by_path(path)
        assert page.mark == "" and page.read_error == "" and page.profile
    assert by_path("/au/cars").text == held
    row = Site.objects.get(id=site["id"])
    assert (row.index_status, row.index_total, row.index_read, row.index_cost) == ("done", 2, 2, 0)
    # The site still turns both away, and still says so.
    assert row.index_refused == 2


def test_a_robots_file_that_cannot_be_read_says_nothing_of_the_pages(fixture_site):  # noqa: F811
    client, site, requests, replies = fixture_site
    read(client, site)
    had = asked(requests, "/au/hotels")
    replies["/robots.txt"] = httpx.Response(503)
    every_week(site)
    # Not asked for, as the file might say not to, and left as it was.
    assert asked(requests, "/au/hotels") == had
    assert all(p.mark == "" and p.profile for p in Page.objects.all())
    # A run someone starts marks them, as it always has, and even then no page has changed.
    read(client, site)
    assert by_path("/au/hotels").mark == "robots"
    del replies["/robots.txt"]
    read(client, site)
    assert changes(client, site) == []


def test_a_round_does_not_take_what_someone_paid_for_lately(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)

    def read_paid(url, error, before_paying):
        return fetch.Fetched(url, HOTELS, "firecrawl", None, final_url=url, charge="none")

    monkeypatch.setattr(fetch, "read_paid", read_paid)
    replies["/au/hotels"] = httpx.Response(503)
    every_week(site)
    assert by_path("/au/hotels").read_via == "direct"
    assert client.get(f"/api/sites/{site['id']}/rereading").json()["pages"] == 3


@pytest.mark.parametrize("final", ["https://example.com/au/flights", "https://elsewhere.example/x"])
def test_where_a_paid_read_ended_up_is_a_redirect(fixture_site, monkeypatch, final):  # noqa: F811
    client, site, _, replies = fixture_site
    answers = [(HOTELS, "https://example.com/au/hotels"), (FLIGHTS, final)]

    def read_paid(url, error, before_paying):
        html, at = answers.pop(0)
        return fetch.Fetched(url, html, "firecrawl", None, final_url=at, charge="none")

    monkeypatch.setattr(fetch, "read_paid", read_paid)
    replies["/au/hotels"] = httpx.Response(403)
    read(client, site)
    read(client, site)
    [row] = changes(client, site)
    assert (row["changed"], row["words"]) == (["redirect"], None)


def test_a_page_that_was_gone_could_have_changed_at_any_time_since(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    read(client, site)
    first = PageVersion.objects.get(page=by_path("/au/hotels")).seen
    replies["/au/hotels"] = httpx.Response(404)
    read(client, site)
    replies["/au/hotels"] = ok(HOTELS.replace("rice terraces", "green terraces"))
    read(client, site)
    back = PageVersion.objects.filter(page=by_path("/au/hotels")).latest("found")
    assert back.changed == ["status", "text"] and back.since == first


def test_a_round_comes_back_soon_to_a_site_whose_pages_are_being_found(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    Site.objects.filter(id=site["id"]).update(find_status="finding")
    every_week(site)
    turn = Schedule.objects.get(kind=rereading.JOB_KIND)
    assert timedelta(minutes=50) < turn.due - timezone.now() <= rereading.SOON


def test_a_round_waits_for_a_site_being_read_and_forgets_one_deleted(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    Site.objects.filter(id=site["id"]).update(index_status="finding")
    Schedule.objects.filter(kind=rereading.JOB_KIND).update(due=timezone.now())
    schedules.tick()
    assert jobs.run_next(("reread_site",))
    assert not Job.objects.filter(kind="index_site", status="queued").exists()
    Site.objects.filter(id=site["id"]).update(index_status="done")
    assert send(client, "delete", f"/api/sites/{site['id']}", {}).status_code == 204
    assert not Schedule.objects.filter(kind=rereading.JOB_KIND).exists()
    # The pages stay, and so does what they said.
    assert PageVersion.objects.filter(site=None).count() == 3 == Page.objects.count()


def test_the_weekly_read_is_nobody_waiting_and_one_asked_for_is(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    Job.objects.filter(status="queued").delete()  # the links of the read just asked for
    Schedule.objects.filter(kind=rereading.JOB_KIND).update(due=timezone.now())
    schedules.tick()
    # Google's automatic imports stand aside for as long as someone waits.
    assert Job.objects.filter(kind="reread_site", status="queued").exists()
    assert not importing.someone_waits()
    assert jobs.run_next(("reread_site",))
    job = Job.objects.get(kind="index_site", status="queued")
    assert not importing.someone_waits()
    job.payload.pop("free")
    job.save()
    assert importing.someone_waits()
    job.payload["free"] = True
    job.save()
    # Nor for the links it found, until someone asks for a read too.
    assert jobs.run_next(("index_site",))
    assert Job.objects.filter(kind="check_links", status="queued").exists()
    assert not importing.someone_waits()
    indexing._queue_link_check(Site.objects.get(id=site["id"]), False)
    assert Job.objects.filter(kind="check_links", status="queued").count() == 1
    assert importing.someone_waits()


def test_only_who_manages_sites_can_turn_it_on_or_off(fixture_site, place):  # noqa: F811
    client, site, _, _ = fixture_site
    read(client, site)
    url = f"/api/sites/{site['id']}/rereading"
    member = Client()
    member.force_login(place["people"]["member"])
    assert member.get(url).status_code == 200
    assert send(member, "put", url, {"on": False}).status_code == 403


# --- what is taken from a page ------------------------------------------------------------


def test_what_is_taken_from_a_page():
    html = """<html><head><meta name="googlebot" content="noindex">
    <meta name="ROBOTS" content="Follow, INDEX">
    <base href="https://example.com/a/"></head><body><header><a href="/">Home</a></header>
    <p>Read <!-- x -->our <a href="guide">full guide</a> first.</p><div role="navigation"><p>
    <a href="/menu">Menu</a></p></div><p><a href="mailto:x@example.com">Write</a></p></body></html>"""
    links = pagefacts.facts(html, "https://example.com/", "Read our full guide first.").links
    extra = pagerecord.take(html, "max-snippet:-1", links)
    assert extra.robots == "follow, googlebot: noindex, index, max-snippet:-1"
    assert extra.links == [["https://example.com/a/guide", "full guide"]]
    for declaration in ('<?xml version="1.0" encoding="UTF-8"?>', '<?xml version="1.0" encoding="UTF-8">'):
        declared = pagerecord.take(declaration + html, "", [])
        assert "googlebot: noindex" in declared.robots
    assert pagerecord.take("", "noindex", []).robots == "noindex"
