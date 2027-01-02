"""Reports on a site (docs/decisions/0233): what they say, that fixed ones stay as they were, and what
a link to one never shows. Every address, query and number is made up."""

import json
import threading
from datetime import timedelta

import pytest
from django.db import connection
from django.test import Client
from django.utils import timezone

from accounts.models import User, Workspace
from briefs.models import Brief
from googledata import query
from googledata.models import OwnQueryDay, PropertyDay, SearchDay, SearchPart
from publishing import holds as publish_holds
from publishing.models import Publication, PublishAttempt, PublishConnection
from sharing import reports
from sharing.models import SiteLink, SiteReport
from sharing.sections import SECTIONS
from sites.models import Site, SiteScope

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
        post_id=1,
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


def put(client, report: dict, status=200, **given) -> dict:
    said = send(client, "put", f"/api/site-reports/{report['id']}", body(fixed=True, **given))
    assert said.status_code == status, said.content
    return said.json()


def test_what_is_added_later_to_a_fixed_report_says_so_and_moves_no_other_date(owner, site):  # noqa: F811
    long = [{"kind": "totals"}, {"kind": "queries", "rows": 10}]
    report = write(owner, site, fixed=True, sections=long)
    was = read(owner, report)
    # Taken out, or cut shorter, nothing is newer.
    put(owner, report, sections=[{"kind": "queries", "rows": 1}])
    now = read(owner, report)
    assert now["kept"] == was["kept"]
    assert part(now, "queries")["rows"] == part(was, "queries")["rows"][:1]
    assert "later than the rest" not in json.dumps(now)
    put(owner, report, sections=[{"kind": "queries", "rows": 1}, {"kind": "pages"}])
    now = read(owner, report)
    assert now["kept"] == was["kept"] and "later than the rest" in part(now, "pages")["notes"][0]
    assert "later than the rest" not in json.dumps(part(now, "queries"))


def test_nothing_is_added_to_a_fixed_report_whose_dates_are_gone(owner, site):  # noqa: F811
    report = write(owner, site, fixed=True, sections=[{"kind": "totals"}])
    was = read(owner, report)
    for model in (PropertyDay, OwnQueryDay, SearchDay):
        model.objects.filter(day__lt=D2).delete()
    SearchPart.objects.filter(day__lt=D2).delete()
    put(owner, report, 400, sections=[{"kind": "totals"}, {"kind": "chart"}])
    assert read(owner, report) == was


@pytest.mark.parametrize(
    "kept",
    [{}, {"x": 1}, {"answers": {}}, {"answers": []}, {"answers": {}, "measures": 3, "periods": None}],
)
def test_figures_kept_another_way_are_unreadable_and_can_be_worked_out_again(owner, site, kept):  # noqa: F811
    report = write(owner, site, fixed=True, sections=[{"kind": "totals"}])
    link = share(owner, site, report)
    SiteReport.objects.update(kept=kept)
    assert owner.get(f"/api/site-reports/{report['id']}").json()["seen"] is None
    seen(link, "/report", 404)
    put(owner, report, sections=[{"kind": "totals"}])
    assert part(read(owner, report), "totals")["now"]


def test_a_draft_made_public_later_is_new_and_one_taken_down_is_not_named(owner, site):  # noqa: F811
    SiteScope.objects.create(
        workspace=Workspace.objects.get(),
        site_id=site,
        kind="exclude",
        host="www.example.com",
        path="/hidden",
    )
    published(site, f"{WWW}new", status="draft")
    noon = timezone.make_aware(timezone.datetime(D2.year, D2.month, D2.day, 13))
    draft = PublishAttempt.objects.get()
    Publication.objects.update(post_status="publish")
    PublishAttempt.objects.create(
        workspace=draft.workspace,
        publication=draft.publication,
        connection=draft.connection,
        action="update",
        post_id=1,
        status="publish",
        post_status="publish",
        post_link=f"{WWW}new",
        sent={"title": "New"},
        finished=noon,
    )
    published(site, f"{WWW}hidden?p=1")
    published(site, "https://[bad")
    report = write(owner, site, fixed=True, sections=[{"kind": "published"}])
    link = share(owner, site, report)
    (row,) = part(seen(link, "/report"), "published")["rows"]
    assert (row["title"], row["updated"]) == ("New", False)
    Publication.objects.filter(id=draft.publication_id).update(post_status="private")
    said = part(seen(link, "/report"), "published")
    assert said["rows"] == [] and said["total"] == 0


def test_an_edit_of_what_someone_else_changed_is_refused(owner, site):  # noqa: F811
    report = write(owner, site, sections=[{"kind": "totals"}])
    at = f"/api/site-reports/{report['id']}"
    mine = body(sections=[{"kind": "chart"}]) | {"updated": report["updated"]}
    assert send(owner, "put", at, mine).status_code == 200
    assert send(owner, "put", at, mine).status_code == 409


def test_a_page_taken_down_stays_out_once_its_brief_is_deleted(owner, site):  # noqa: F811
    row = published(site, f"{WWW}gone")
    kept = write(owner, site, fixed=True, sections=[{"kind": "published"}])
    link = share(owner, site, kept)
    assert part(seen(link, "/report"), "published")["total"] == 1
    Publication.objects.filter(id=row.id).update(post_status="private")
    assert part(seen(link, "/report"), "published")["rows"] == []
    assert send(owner, "delete", f"/api/briefs/{row.brief_id}").status_code == 204
    assert not Publication.objects.exists()
    assert part(seen(link, "/report"), "published")["rows"] == []


def again(row: Publication, link: str, title: str, post_id=1):
    """Sent once more, two months on, as it is called now."""
    first = PublishAttempt.objects.filter(publication=row).first()
    PublishAttempt.objects.create(
        workspace=row.workspace,
        publication=row,
        connection=row.connection,
        action="update" if post_id == 1 else "create",
        post_id=post_id,
        status="publish",
        post_status="publish",
        post_link=link,
        sent={"title": title},
        finished=first.finished + timedelta(days=60),
    )
    Publication.objects.filter(id=row.id).update(post_id=post_id, post_link=link)


@pytest.mark.parametrize("fixed", [True, False])
def test_a_page_is_called_what_it_is_called_now(owner, site, fixed):  # noqa: F811
    row = published(site, f"{WWW}merger", title="Our merger with Acme")
    only = [{"on": "page", "operator": "not_contains", "value": "secret plan"}]
    link = share(
        owner, site, write(owner, site, fixed=fixed, sections=[{"kind": "published"}], about={"only": only})
    )
    assert part(seen(link, "/report"), "published")["rows"][0]["title"] == "Our merger with Acme"
    again(row, f"{WWW}news", "Company news")
    (said,) = part(seen(link, "/report"), "published")["rows"]
    assert (said["title"], said["address"]) == ("Company news", f"{WWW}news")
    # Nor does a new address get past the report's own filter.
    Publication.objects.filter(id=row.id).update(post_link=f"{WWW}secret%20plan")
    assert part(seen(link, "/report"), "published")["rows"] == []


@pytest.mark.parametrize("fixed", [True, False])
def test_a_post_replaced_by_another_is_not_named(owner, site, fixed):  # noqa: F811
    row = published(site, f"{WWW}launch", title="Secret client launch")
    link = share(owner, site, write(owner, site, fixed=fixed, sections=[{"kind": "published"}]))
    assert part(seen(link, "/report"), "published")["total"] == 1
    again(row, f"{WWW}hello", "Hello", post_id=2)
    said = part(seen(link, "/report"), "published")
    assert (said["rows"], said["total"]) == ([], 0)


@pytest.mark.parametrize("fixed", [True, False])
def test_a_page_moved_since_is_still_the_same_page(owner, site, fixed):  # noqa: F811
    first = published(site, f"{WWW}news", title="First")
    link = share(owner, site, write(owner, site, fixed=fixed, sections=[{"kind": "published"}]))
    # Moved in WordPress, which only a later look there told us, and another put in its place.
    Publication.objects.filter(id=first.id).update(post_link=f"{WWW}old-news")
    published(site, f"{WWW}news", title="Second")
    said = part(seen(link, "/report"), "published")
    assert "publication" not in json.dumps(said)
    addresses = {(row["title"], row["address"]) for row in said["rows"]}
    assert addresses == {("First", f"{WWW}old-news")} | (set() if fixed else {("Second", f"{WWW}news")})


def test_a_post_found_there_and_linked_is_updated_and_not_new(owner, site):  # noqa: F811
    row = published(site, f"{WWW}years-old", action="update")
    first = PublishAttempt.objects.get()
    # The first try asked to make one, and stopped because a post was there already.
    PublishAttempt.objects.create(
        workspace=first.workspace,
        publication=row,
        connection=first.connection,
        action="create",
        asked="exists",
        status="draft",
        finished=first.finished - timedelta(hours=1),
    )
    said = part(read(owner, write(owner, site, sections=[{"kind": "published"}])), "published")
    assert [found["updated"] for found in said["rows"]] == [True]


def test_nothing_is_said_to_have_moved_when_most_days_are_missing(owner, site):  # noqa: F811
    sections = [{"kind": "queries_up"}]
    report = write(owner, site, sections=sections)
    assert part(read(owner, report), "queries_up")["rows"]
    # The one day the dates compared with had anything on. The quiet ones around it say nothing.
    SearchDay.objects.filter(day=BEFORE).delete()
    SearchPart.objects.filter(day=BEFORE).exclude(kind="total").delete()
    said = part(read(owner, report), "queries_up")
    assert said["absent"] and said["rows"] == []


def test_a_report_with_nothing_to_say_can_still_be_opened(owner, site, monkeypatch):  # noqa: F811
    report = write(owner, site, sections=[{"kind": "totals"}])

    def refused(*args, **kwargs):
        raise query.Refused("There are none of these.")

    monkeypatch.setattr(reports, "said", refused)
    said = owner.get(f"/api/site-reports/{report['id']}")
    assert said.status_code == 200, said.content
    assert said.json()["seen"] is None and said.json()["problem"] and said.json()["report"]["about"]


@pytest.mark.parametrize("other", ["link", "site"])
def test_deleting_a_report_waits_its_turn(owner, site, monkeypatch, other):  # noqa: F811
    """While a link to it is being made, or its site is being deleted."""
    report = write(owner, site, sections=[{"kind": "totals"}])
    share(owner, site, report)
    second, said = Client(), {}
    second.force_login(User.objects.get())
    gone = f"/api/site-reports/{report['id']}"

    def delete():
        try:
            said["delete"] = send(second, "delete", gone).status_code
        finally:
            connection.close()

    thread = threading.Thread(target=delete, daemon=True)

    def begin():
        if thread.ident is None:
            thread.start()
            # Long enough to reach the lock it has to wait for.
            thread.join(2)

    if other == "link":
        real = SiteLink.lock_with
        monkeypatch.setattr(SiteLink, "lock_with", lambda self, word: (begin(), real(self, word))[1])
        body_ = {"report_id": report["id"]}
        assert send(owner, "post", f"/api/sites/{site}/links", body_).status_code == 201
    else:
        real = publish_holds.remove_for_site
        monkeypatch.setattr(publish_holds, "remove_for_site", lambda *a: (begin(), real(*a))[1])
        assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    thread.join(20)
    assert said["delete"] == (204 if other == "link" else 404)
    assert not SiteReport.objects.exists() and not SiteLink.objects.exists()
