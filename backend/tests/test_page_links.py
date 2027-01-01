"""The links between a site's pages: where on a page each is, where it leads, and how much of
the site they are known from (decision 0205)."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from briefs import jobs
from engine import extract, pagefacts
from sites import linkchecks, linkgraph
from sites.models import LinkCheck, Page, PageLink, Site

from .test_site_index import (  # noqa: F401 - fixtures
    CARS,
    HTML,
    asked,
    by_path,
    fixture_site,
    page,
    read,
    site_web,
)
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

ARTICLE = """
<p>Most people book their <a href="/in-text">cheap Bali flights</a> early in the dry season,
when the fares are lower and seats are easier to find.</p>
<p><a href="/whole">A guide to packing light for two weeks in the tropics</a></p>
<p>The weather turns in November, so plan around it and carry a light jacket for the plane.</p>
"""


def classified(html: str) -> dict[str, str]:
    text = "\n\n".join(b["text"] for b in extract.extract(html, "https://example.com/a").blocks if b["text"])
    return {
        link.address.removeprefix("https://example.com"): link.place
        for link in pagefacts.facts(html, "https://example.com/a", text).links
    }


def test_links_in_menus_headers_footers_and_sidebars_are_told_from_the_texts():
    html = (
        "<html><body>"
        '<header><a href="/logo">Home</a><nav><a href="/menu">Flights</a></nav></header>'
        f'<main><article><h1>Flying to Bali</h1>{ARTICLE}<aside><a href="/aside">Read next</a></aside>'
        "</article></main>"
        '<div role="navigation"><a href="/crumbs">Guides</a></div>'
        '<footer><p>All about <a href="/foot">our company</a></p></footer>'
        "</body></html>"
    )
    assert classified(html) == {
        "/logo": "header",
        "/menu": "nav",
        "/in-text": "text",
        "/whole": "text",
        "/aside": "aside",
        "/crumbs": "nav",
        "/foot": "footer",
    }


def test_a_page_that_marks_no_menu_still_tells_its_text_from_the_rest():
    html = (
        "<html><body>"
        '<div class="top"><a href="/a">Flights</a> <a href="/b">Hotels</a> <a href="/c">Cars</a></div>'
        f"<div><h1>Flying to Bali</h1>{ARTICLE}</div>"
        "</body></html>"
    )
    found = classified(html)
    assert found["/in-text"] == "text"
    assert [found[p] for p in ("/a", "/b", "/c")] == ["other"] * 3


def test_a_picture_on_its_own_is_not_a_link_in_the_text():
    body = f'<p><a href="/pic"><img src="x.png" alt="Beach"></a></p>{ARTICLE}'
    assert classified(f"<html><body><main><h1>Bali</h1>{body}</main></body></html>")["/pic"] == "other"


def test_a_huge_menu_never_pushes_out_the_links_in_the_text(monkeypatch):
    monkeypatch.setattr(pagefacts, "MAX_LINKS", 3)
    menu = "".join(f'<a href="/m{n}">Menu {n}</a>' for n in range(10))
    html = f"<html><body><nav>{menu}</nav><main><h1>Bali</h1>{ARTICLE}</main></body></html>"
    found = classified(html)
    assert len([p for p in found.values() if p == "nav"]) == 3
    assert found["/in-text"] == "text"


def test_a_comment_inside_a_sentence_does_not_hide_a_link_in_it():
    body = '<p>Read our <!-- -->guide to <a href="/commented">composting scraps</a> first.</p>'
    html = f"<html><body><main><h1>Bali</h1>{body}{ARTICLE}</main></body></html>"
    assert classified(html)["/commented"] == "text"


# --- reading and checking --------------------------------------------------------------


def check() -> None:
    while jobs.run_next(("check_links",)):
        pass


def graph(site: dict) -> tuple[Site, dict]:
    held = Site.objects.get(id=site["id"])
    found = linkgraph.links(held.workspace_id, held)
    return held, linkgraph.resolve(held.workspace_id, held, [link.address for link in found])


LINKING = page(
    "Car hire in Bali | Example",
    "Car hire in Bali",
    (
        "Scooter rental",
        'Scooter rental in Bali needs a licence, as <a href="/au/gone">this old guide</a> says, and '
        '<a href="/au/old">the older one</a> or <a href="/au/hotels/">a hotel</a> too.',
    ),
)


@pytest.mark.django_db(transaction=True)
def test_addresses_no_page_answers_for_are_asked_for_and_redirects_followed(fixture_site):  # noqa: F811
    client, site, requests, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    replies["/au/gone"] = httpx.Response(404)
    replies["/au/old"] = httpx.Response(301, headers={"location": "/au/flights"})
    replies["/au/hotels/"] = httpx.Response(301, headers={"location": "/au/hotels"})
    read(client, site)
    before = asked(requests, "/au/hotels")
    check()
    # A page the run read at the linked address isn't asked for again.
    assert asked(requests, "/au/hotels") == before + 1  # only where `/au/hotels/` leads
    assert set(LinkCheck.objects.values_list("address", flat=True)) == {
        "https://example.com/au/gone",
        "https://example.com/au/old",
        "https://example.com/au/hotels/",
    }
    held, targets = graph(site)
    gone = targets["https://example.com/au/gone"]
    assert (gone.status, gone.broken, gone.redirected, gone.page) == (404, True, False, None)
    old = targets["https://example.com/au/old"]
    assert (old.page, old.redirected, old.broken) == (by_path("/au/flights").id, True, False)
    assert old.final == "https://example.com/au/flights"
    slash = targets["https://example.com/au/hotels/"]
    assert (slash.page, slash.redirected) == (by_path("/au/hotels").id, True)
    # Other websites are never asked for.
    assert not any("elsewhere" in address for address in targets)
    assert linkgraph.coverage(held.workspace_id, held) == linkgraph.Coverage(3, 3)


@pytest.mark.django_db(transaction=True)
def test_a_link_check_stopped_part_way_carries_on(fixture_site, monkeypatch):  # noqa: F811
    client, site, requests, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    for path in ("/au/gone", "/au/old", "/au/hotels/"):
        replies[path] = httpx.Response(404)
    read(client, site)
    seen = []

    real = linkchecks.ask

    def stops(address, rules, pace):
        if seen:
            raise SystemExit
        seen.append(address)
        return real(address, rules, pace)

    monkeypatch.setattr(linkchecks, "ask", stops)
    with pytest.raises(SystemExit):
        check()
    monkeypatch.setattr(linkchecks, "ask", real)
    job = jobs.Job.objects.get(kind="check_links")
    jobs.Job.objects.filter(id=job.id).update(status="queued")
    check()
    assert LinkCheck.objects.count() == 3
    first = seen[0].removeprefix("https://example.com")
    assert asked(requests, first) == 1


@pytest.mark.django_db(transaction=True)
def test_pages_read_by_older_rules_are_read_in_full_again(fixture_site):  # noqa: F811
    client, site, requests, replies = fixture_site
    read(client, site)
    Page.objects.update(links_version=None)
    held = Site.objects.get(id=site["id"])
    assert linkgraph.coverage(held.workspace_id, held) == linkgraph.Coverage(3, 0)
    assert list(linkgraph.links(held.workspace_id, held)) == []

    async def flights(request):
        if "if-none-match" in request.headers:
            return httpx.Response(304)
        return httpx.Response(200, headers=HTML, stream=httpx.ByteStream(CARS.encode()))

    replies["/au/flights"] = flights
    requests.clear()
    read(client, site)
    assert by_path("/au/flights").links_version == pagefacts.LINKS_VERSION
    assert not any("if-none-match" in r.headers for r in requests if r.url.path == "/au/flights")
    assert linkgraph.coverage(held.workspace_id, held).read == 3


@pytest.mark.django_db(transaction=True)
def test_links_are_counted_only_from_pages_that_stand_for_themselves(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(301, headers={"location": "/au/flights"})
    read(client, site)
    held = Site.objects.get(id=site["id"])
    sources = {link.source for link in linkgraph.links(held.workspace_id, held)}
    assert by_path("/au/cars").id not in sources
    assert PageLink.objects.filter(page=by_path("/au/flights"), place="nav").exists()


@pytest.mark.django_db(transaction=True)
def test_a_later_read_of_the_linked_address_outranks_an_older_answer(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    for path in ("/au/gone", "/au/old", "/au/hotels/"):
        replies[path] = httpx.Response(404)
    read(client, site)
    check()
    address = "https://example.com/au/cars"
    held = Site.objects.get(id=site["id"])
    LinkCheck.objects.create(
        workspace_id=held.workspace_id,
        address=address,
        status=200,
        final_address="https://example.com/au/flights",
        redirected=True,
        checked_at=by_path("/au/cars").read_at - timedelta(days=1),
    )
    found = linkgraph.resolve(held.workspace_id, held, [address])[address]
    assert (found.page, found.redirected) == (by_path("/au/cars").id, False)


@pytest.mark.django_db(transaction=True)
def test_a_broken_link_is_not_credited_to_a_page_spelt_nearly_the_same(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    for path in ("/au/gone", "/au/old", "/au/hotels/"):
        replies[path] = httpx.Response(404)
    read(client, site)
    check()
    _, targets = graph(site)
    slash = targets["https://example.com/au/hotels/"]
    assert (slash.page, slash.broken) == (None, True)


@pytest.mark.django_db(transaction=True)
def test_a_redirect_to_no_real_host_or_no_answer_leaves_the_link_unchecked(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    for path in ("/au/gone", "/au/old", "/au/hotels/"):
        replies[path] = httpx.Response(404)
    replies["/au/gone"] = httpx.Response(301, headers={"location": "https://xn--/"})
    read(client, site)
    check()
    _, targets = graph(site)
    gone = targets["https://example.com/au/gone"]
    assert (gone.status, gone.checked, gone.broken) == (None, False, False)
    assert targets["https://example.com/au/old"].broken  # the ones after it are still asked


@pytest.mark.django_db(transaction=True)
def test_a_refused_or_failed_second_check_keeps_what_was_learned(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    for path in ("/au/gone", "/au/hotels/"):
        replies[path] = httpx.Response(404)
    replies["/au/old"] = httpx.Response(301, headers={"location": "/au/flights"})
    read(client, site)
    check()
    replies["/au/gone"] = replies["/au/old"] = httpx.Response(503)
    jobs.Job.objects.filter(kind="check_links").update(status="queued", created=timezone.now())
    check()
    _, targets = graph(site)
    assert targets["https://example.com/au/gone"].broken
    assert targets["https://example.com/au/old"].page == by_path("/au/flights").id


def test_what_is_kept_from_an_earlier_check():
    def found(status, final="", redirected=False):
        return {"status": status, "final_address": final, "redirected": redirected}

    keeps = linkchecks.keeps_the_last
    assert keeps((404, "", False), found(503))
    assert keeps((404, "https://example.com/gone", True), found(429, "https://example.com/gone", True))
    assert not keeps((404, "https://example.com/gone", True), found(503, "https://example.com/new", True))
    assert not keeps((404, "", False), found(200))
    assert not keeps((503, "", False), found(None))


@pytest.mark.django_db(transaction=True)
def test_an_old_answer_is_dropped_once_a_page_is_read_there(fixture_site):  # noqa: F811
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    read(client, site)
    held = Site.objects.get(id=site["id"])
    at = by_path("/au/flights").address
    LinkCheck.objects.create(
        workspace_id=held.workspace_id, address=at, status=404, checked_at=timezone.now()
    )
    check()
    assert not LinkCheck.objects.filter(address=at).exists()


@pytest.mark.django_db(transaction=True)
def test_noting_which_pages_are_linked_holds_the_site_first(fixture_site):  # noqa: F811
    """As finding pages does, or each could wait for a listing the other has."""
    client, site, _, replies = fixture_site
    replies["/au/cars"] = httpx.Response(200, headers=HTML, text=LINKING)
    replies["/au/gone"] = httpx.Response(404)
    replies["/au/old"] = httpx.Response(301, headers={"location": "/au/flights"})
    replies["/au/hotels/"] = httpx.Response(301, headers={"location": "/au/hotels"})
    read(client, site)
    with CaptureQueriesContext(connection) as queries:
        check()
    said = [q["sql"] for q in queries]
    noted = next(i for i, sql in enumerate(said) if sql.startswith("UPDATE") and '"linked_on"' in sql)
    began = max(i for i, sql in enumerate(said[:noted]) if sql.startswith("BEGIN"))
    assert any('FROM "sites_site"' in sql and "FOR NO KEY UPDATE" in sql for sql in said[began:noted])
