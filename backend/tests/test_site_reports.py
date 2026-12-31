"""Reports on a site (docs/decisions/0233): what they say, that fixed ones stay as they were, and what
a link to one never shows. Every address, query and number is made up."""

import json
from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from accounts.models import User, Workspace
from briefs.models import Brief
from googledata.models import OwnQueryDay, PropertyDay, SearchDay
from publishing.models import Publication, PublishAttempt, PublishConnection
from sharing.models import SiteLink, SiteReport
from sharing.sections import SECTIONS
from sites.models import Site

from .helpers import send
from .test_performance_screen import (  # noqa: F401 - fixtures
    BEFORE,
    D2,
    GUIDE,
    SHOP,
    WWW,
    fake,
    own_page,
    site,
)
from .test_site_links import seen

pytestmark = pytest.mark.django_db(transaction=True)

ABOUT = {"measures": ["clicks", "impressions", "ctr", "position"]}
EVERY = [{"kind": kind, **({"text": "We moved the shop."} if kind == "notes" else {})} for kind in SECTIONS]


def body(sections=None, about=None, **more) -> dict:
    return {"title": "November", "about": {**ABOUT, **(about or {})}, "sections": sections or EVERY, **more}


def write(client, site_id, status=201, **given) -> dict:
    said = send(client, "post", f"/api/sites/{site_id}/site-reports", body(**given))
    assert said.status_code == status, said.content
    return said.json()


def read(client, report: dict) -> dict:
    said = client.get(f"/api/site-reports/{report['id']}")
    assert said.status_code == 200, said.content
    return said.json()["seen"]


def share(client, site_id, report: dict, status=201, **more) -> dict:
    said = send(client, "post", f"/api/sites/{site_id}/links", {"report_id": report["id"], **more})
    assert said.status_code == status, said.content
    return said.json()


def part(said: dict, kind: str) -> dict:
    (one,) = [section for section in said["sections"] if section["kind"] == kind]
    return one["answer"]


def published(site_id, link: str, title="Clean &amp; clear", status="publish", when=None, action="create"):
    workspace = Workspace.objects.get()
    connection = PublishConnection.objects.first() or PublishConnection.objects.create(
        workspace=workspace,
        site_id=site_id,
        name="Blog",
        rest_root=f"{WWW}wp-json/",
        password="abcdEFGH1234ijklMNOP5678",
    )
    brief = Brief.objects.create(workspace=workspace, keyword="secret keyword", title="Secret brief")
    row = Publication.objects.create(
        workspace=workspace, brief=brief, connection=connection, post_id=1, post_link=link, post_status=status
    )
    PublishAttempt.objects.create(
        workspace=workspace,
        publication=row,
        connection=connection,
        action=action,
        status=status,
        post_status=status,
        post_link=link,
        sent={"title": title},
        finished=when or timezone.make_aware(timezone.datetime(D2.year, D2.month, D2.day, 12)),
    )
    return row


def test_a_report_says_what_its_sections_ask(owner, site):  # noqa: F811
    report = write(owner, site)
    said = read(owner, report)
    assert [s["kind"] for s in said["sections"]] == list(SECTIONS)
    totals = part(said, "totals")
    assert (totals["now"], totals["before"]) == (part(said, "chart")["now"], part(said, "chart")["before"])
    assert [r["name"] for r in part(said, "queries_up")["rows"]] == ["gutter guard"]
    assert [r["name"] for r in part(said, "queries_down")["rows"]] == ["leaf blower"]
    assert part(said, "pages")["rows"][0]["name"] in (GUIDE, SHOP)
    assert said["sections"][-1]["text"] == "We moved the shop." and said["kept"] is None
    listed = owner.get(f"/api/sites/{site}/site-reports").json()
    assert [r["title"] for r in listed["reports"]] == ["November"]
    assert {s["id"] for s in listed["sections"]} == set(SECTIONS)
    few = write(owner, site, sections=[{"kind": "queries", "rows": 1, "heading": "Best query"}])
    (one,) = read(owner, few)["sections"]
    assert one["heading"] == "Best query" and len(one["answer"]["rows"]) == 1 and one["answer"]["total"] == 2


def test_the_figures_of_a_fixed_report_stay(owner, site):  # noqa: F811
    fixed, live = write(owner, site, fixed=True), write(owner, site)
    was = read(owner, fixed)
    assert was["kept"] and was["sections"] == read(owner, live)["sections"]
    link = share(owner, site, fixed)
    for model in (PropertyDay, OwnQueryDay, SearchDay):
        model.objects.all().delete()
    assert read(owner, fixed) == was
    assert read(owner, live)["sections"] != was["sections"]
    # Nor do a new note, another order or another title change a number, or say they are newer.
    change = body(sections=[{"kind": "notes", "text": "Later."}, *EVERY[:-1]], fixed=True)
    said = send(owner, "put", f"/api/site-reports/{fixed['id']}", {**change, "title": "Then"})
    assert said.status_code == 200, said.content
    now = read(owner, fixed)
    assert (now["title"], now["kept"]) == ("Then", was["kept"])
    assert now["sections"][1:] == was["sections"][:-1]
    assert seen(link, "/report")["sections"] == now["sections"]


def test_a_section_added_to_a_fixed_report_is_for_its_dates(owner, site):  # noqa: F811
    report = write(owner, site, fixed=True, sections=[{"kind": "totals"}], about={"range": "7"})
    row = SiteReport.objects.get()
    row.kept["periods"] = [{"start": str(BEFORE), "end": str(BEFORE)}]
    row.save()
    change = body(sections=[{"kind": "totals"}, {"kind": "chart"}], about={"range": "7"}, fixed=True)
    assert send(owner, "put", f"/api/site-reports/{report['id']}", change).status_code == 200
    said = read(owner, report)
    assert said["period"] == {"start": str(BEFORE), "end": str(BEFORE)}
    assert [p["start"] for p in part(said, "chart")["points"]] == [str(BEFORE)]
    # Other dates are another report: everything is worked out again.
    assert send(owner, "put", f"/api/site-reports/{report['id']}", body(fixed=True)).status_code == 200
    assert read(owner, report)["period"]["end"] == str(D2)


def test_what_rose_is_said_only_where_it_can_be(owner, site):  # noqa: F811
    up = [{"kind": "queries_up"}]
    write(owner, site, 400, sections=up, about={"compare": "none"})
    write(owner, site, 400, sections=up, about={"measures": ["position"]})
    uneven = write(owner, site, sections=up, about={"compare": f"{BEFORE}_{BEFORE}"})
    answer = part(read(owner, uneven), "queries_up")
    assert answer["absent"] and answer["rows"] == [] and "same length" in answer["notes"][0]


def test_what_was_published_is_only_what_is_public(owner, site):  # noqa: F811
    published(site, f"{WWW}new")
    changed = published(site, f"{WWW}old", title="<b>Old</b>", action="update")
    published(site, f"{WWW}draft", status="draft")
    published(site, f"{WWW}private", status="private")
    published(site, "https://elsewhere.example/new")
    published(site, "javascript:alert(1)")
    published(site, f"{WWW}long-ago", when=timezone.now() - timedelta(days=900))
    taken_down = published(site, f"{WWW}gone")
    Publication.objects.filter(id=taken_down.id).update(post_status="draft")
    report = write(owner, site, sections=[{"kind": "published"}])
    rows = part(read(owner, report), "published")["rows"]
    assert {(r["title"], r["address"], r["updated"]) for r in rows} == {
        ("Clean & clear", f"{WWW}new", False),
        ("Old", f"{WWW}old", True),
    }
    assert changed.brief.title not in json.dumps(rows) and "secret" not in json.dumps(rows).lower()
    only = [{"on": "page", "operator": "not_contains", "value": "/OLD"}]
    kept = write(owner, site, sections=[{"kind": "published"}], about={"only": only})
    assert [r["address"] for r in part(read(owner, kept), "published")["rows"]] == [f"{WWW}new"]


def test_a_link_to_a_report_shows_it_and_nothing_else(owner, site):  # noqa: F811
    page = own_page(site, GUIDE)
    published(site, f"{WWW}new")
    person, workspace = User.objects.get(), Workspace.objects.get()
    User.objects.filter(id=person.id).update(name="Mallory Private")
    only = [{"on": "query", "operator": "not_contains", "value": "secret project"}]
    report = write(owner, site, about={"measures": ["position", "clicks"], "only": only})
    link = share(owner, site, report, name="For the client")
    assert link["report"] == "November" and link["shows"] is None
    assert seen(link)["report"] and seen(link)["site"] == ""
    told = json.dumps(seen(link, "/report"))
    for secret in (
        "Mallory",
        person.email,
        str(person.id),
        str(page.id),
        str(workspace.id),
        workspace.name,
        site,
        report["id"],
        "For the client",
        "secret",
        "impressions",
        "Secret brief",
        "cost",
    ):
        assert secret not in told, secret
    # Nothing it is asked for changes it, and none of the screens open.
    assert json.dumps(seen(link, "/report", range="7", country="nzl", q="leaf")) == told
    for name in ("chart", "queries", "pages"):
        seen(link, f"/screens/{name}", 404)
    # Nor does a link to figures open a report.
    shows = {"screens": ["chart"], "measures": ["clicks"]}
    figures = send(owner, "post", f"/api/sites/{site}/links", {"shows": shows}).json()
    seen(figures, "/report", 404)


def test_a_link_to_a_report_has_a_password_and_an_end_like_any_other(owner, site, settings):  # noqa: F811
    report = write(owner, site)
    link = share(owner, site, report, password="correct horse")
    assert seen(link)["locked"] and "report" not in json.dumps(seen(link)).replace('"report": false', "")
    seen(link, "/report", 403)
    visitor = Client()
    right = {"password": "correct horse"}
    at = f"/api/view/{link['token']}/unlock"
    assert visitor.post(at, right, content_type="application/json").status_code == 204
    seen(link, "/report", visitor=visitor)
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "report": 1}
    seen(link, "/report", 429, visitor=visitor)
    # It can be changed, but not into a link to something else.
    change = {"report_id": report["id"], "name": "Kim"}
    assert send(owner, "put", f"/api/site-links/{link['id']}", change).json()["name"] == "Kim"
    other = {"shows": {"screens": ["chart"], "measures": ["clicks"]}}
    assert send(owner, "put", f"/api/site-links/{link['id']}", other).status_code == 400
    assert owner.get(f"/api/sites/{site}/site-reports").json()["reports"][0]["links"] == 1
    assert send(owner, "delete", f"/api/site-reports/{report['id']}").status_code == 204
    seen(link, status=404)
    assert not SiteLink.objects.exists()


def test_a_report_never_leads_to_another_site(owner, site):  # noqa: F811
    report = write(owner, site)
    link = share(owner, site, report)
    workspace = Workspace.objects.get()
    second = Site.objects.create(workspace=workspace, name="Second", home="https://second.example/")
    share(owner, str(second.id), report, 404)
    send_both = {"report_id": report["id"], "shows": {"screens": ["chart"], "measures": ["clicks"]}}
    assert send(owner, "post", f"/api/sites/{site}/links", send_both).status_code == 400
    assert send(owner, "post", f"/api/sites/{site}/links", {}).status_code == 400
    # A row no code makes: a link at one site, to another's report.
    SiteLink.objects.filter(id=link["id"]).update(site=second)
    seen(link, "/report", 404)


def test_a_report_another_version_kept_is_listed_and_can_be_deleted(owner, site):  # noqa: F811
    report = write(owner, site, fixed=True)
    link = share(owner, site, report)
    for broken in (
        {"about": {"measures": ["cost"]}},
        {"about": ABOUT, "sections": [{"rows": 3}]},
        {"sections": EVERY, "kept": {}},
        {"kept": {**SiteReport.objects.get().kept, "answers": {"totals": {"now": "a"}}}},
    ):
        SiteReport.objects.update(**broken)
        seen(link, "/report", 404)
        assert read(owner, report) is None
        assert owner.get(f"/api/sites/{site}/site-reports").status_code == 200
    # A section since taken out of the app is passed over.
    SiteReport.objects.update(fixed=False, sections=[{"kind": "gone"}, {"kind": "totals"}])
    assert [s["kind"] for s in read(owner, report)["sections"]] == ["totals"]
    assert send(owner, "delete", f"/api/site-reports/{report['id']}").status_code == 204


def test_what_cannot_be_shown_is_refused(owner, site):  # noqa: F811
    write(owner, site, 400, sections=[{"kind": "settings"}])
    write(owner, site, 400, sections=[{"kind": "notes", "text": "  "}])
    write(owner, site, 400, sections=[{"kind": "queries"}], about={"type": "discover"})
    write(owner, site, 422, sections=[{"kind": "queries", "rows": 51}])
    write(owner, site, 422, sections=[{"kind": "totals"}] * 21)
    write(owner, site, 422, sections=[{"kind": "notes", "text": "a\x00b"}])
    write(owner, site, 400, about={"range": "2020-01-01_2020-01-31"}, fixed=True)


def test_reports_go_with_their_site(owner, site):  # noqa: F811
    share(owner, site, write(owner, site))
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert not SiteReport.objects.exists() and not SiteLink.objects.exists()
