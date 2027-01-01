"""Google's index and Core Web Vitals through the public API: docs/decisions/0200. Every address
and number is made up."""

import importlib
import pkgutil
from datetime import date, timedelta

import pytest
from django.utils import timezone
from ninja import Schema

import publicapi
from accounts.models import Membership, Workspace
from briefs.models import Schedule
from googleindex import checking
from googleindex.models import IndexChange, PageIndex, Sitemap, SitemapCheck, SitemapPage
from publicapi.models import ApiToken
from webvitals import listing as vitals
from webvitals import reading
from webvitals.models import PageVitals, SiteVitals

from .test_google_index import HOME, add_pages
from .test_publicapi import make_workspace
from .test_search_console import site_for

pytestmark = pytest.mark.django_db
NOW = timezone.now().replace(microsecond=0)
EVERY = ("indexing", "indexing/pages", "indexing/sitemaps", "web-vitals", "web-vitals/pages")
ONE = ("indexing/page", "web-vitals/page")


@pytest.fixture
def site(owner) -> str:
    return site_for(owner, HOME)


@pytest.fixture
def ask(client, owner):
    """Ask as an agent does: with a token and no session."""
    workspace = Workspace.objects.get()
    maker = Membership.objects.get(organisation=workspace.organisation).user
    _token, secret = ApiToken.issue(workspace, "agent", maker)

    def run(site: str, at: str, code: int = 200, /, **asked) -> dict:
        head = {"Authorization": f"Bearer {secret}"}
        got = client.get(f"/api/v1/sites/{site}/{at}", asked, headers=head)
        assert got.status_code == code, got.content
        return got.json()

    return run


@pytest.fixture
def clicks(monkeypatch):
    def give(found: dict) -> None:
        monkeypatch.setattr(checking, "clicks_of", lambda w, s: {p.id: n for p, n in found.items()})
        for module in (checking, vitals):
            monkeypatch.setattr(module.search_pages, "_last_day", lambda w, s: date(2026, 12, 28))

    return give


def answered(page, indexed: bool, reason: str, **more) -> None:
    own = {"workspace_id": page.workspace_id, "page": page, "address": page.address, "indexed": indexed}
    PageIndex.objects.create(**own, coverage=reason, tried=NOW, checked=NOW, **more)
    IndexChange.objects.create(**own, coverage=reason, seen=NOW)


def measured(model, workspace_id, address: str, **more) -> None:
    fields = {"form": "phone", "tried": NOW, "checked": NOW, "lcp": 1800, "inp": 90, "cls": 0.02}
    model.objects.create(workspace_id=workspace_id, address=address, **{**fields, **more})


def test_how_the_site_stands_and_what_isnt_known(ask, site):
    first, second, _third = add_pages(site, "a", "b", "c")
    answered(first, True, "Submitted and indexed")
    answered(second, False, "Crawled - currently not indexed")
    said = ask(site, "indexing")
    assert [said[k] for k in ("pages", "indexed", "not_indexed", "unknown")] == [3, 1, 1, 1]
    assert [r["reason"] for r in said["reasons"]] == [
        "Crawled - currently not indexed",
        "Submitted and indexed",
    ]
    notes = " ".join(said["notes"])
    assert "no Search Console property" in notes and "clicks are null" in notes
    assert "1 page has no answer from Google, so it is neither indexed nor not indexed." in notes


def test_pages_are_filtered_sorted_and_given_in_parts(ask, site, clicks):
    first, second, third = add_pages(site, "a", "b", "c")
    clicks({second: 9, third: 4})
    answered(first, True, "Submitted and indexed")
    answered(second, False, "Crawled - currently not indexed")
    said = ask(site, "indexing/pages", limit=2)
    assert said["total_rows"] == 3
    assert [(r["address"], r["clicks"], r["status"]) for r in said["rows"]] == [
        (HOME + "b", 9, "not-indexed"),
        (HOME + "c", 4, "unknown"),
    ]
    assert [r["clicks"] for r in ask(site, "indexing/pages", offset=2)["rows"]] == [0]
    assert ask(site, "indexing/pages", status="indexed")["rows"][0]["address"] == HOME + "a"
    assert ask(site, "indexing/pages", need="dropped")["total_rows"] == 0
    ask(site, "indexing/pages", 422, need="something")
    ask(site, "indexing/pages", 422, limit=5001)


def test_a_page_is_found_by_its_address_however_it_is_spelled(ask, site):
    [page] = add_pages(site, "a")
    answered(page, True, "Submitted and indexed", robots="ALLOWED")
    said = ask(site, "indexing/page", address=HOME.upper().replace("HTTPS", "https") + "a#top")
    assert (said["id"], said["robots"], len(said["history"])) == (str(page.id), "ALLOWED", 1)
    ask(site, "indexing/page", 404, address=HOME + "other")
    ask(site, "indexing/page", 400, address="a")
    ask(site, "web-vitals/page", 404, address=HOME + "other")


def test_sitemaps_say_what_couldnt_be_read(ask, site):
    [page] = add_pages(site, "a")
    answered(page, True, "Submitted and indexed")
    own = {"workspace_id": page.workspace_id, "site_id": site}
    good = Sitemap.objects.create(
        **own, address=HOME + "a.xml", key=HOME + "a.xml", site_url=HOME, read=NOW, holds=2, away=1
    )
    Sitemap.objects.create(**own, address=HOME + "b.xml", key=HOME + "b.xml", site_url=HOME)
    SitemapPage.objects.create(workspace_id=page.workspace_id, sitemap=good, page=page)
    SitemapCheck.objects.create(**own, tried=NOW, checked=NOW, problem="unreachable")
    said = ask(site, "indexing/sitemaps")
    assert [(r["holds"], r["away"], r["indexed"]) for r in said["sitemaps"]] == [
        (2, 1, 1),
        (None, None, None),
    ]
    assert "1 sitemap hasn't been read whole here" in said["notes"][-1]
    assert "couldn't be asked the last time: Google isn't answering." in " ".join(said["notes"])
    assert ask(site, "indexing/pages", sitemap=str(good.id))["total_rows"] == 1
    unread = said["sitemaps"][1]["id"]
    # Nothing found in one that wasn't read isn't none.
    assert "isn't fully known" in ask(site, "indexing/pages", sitemap=unread)["notes"][-1]
    ask(site, "indexing/pages", 404, sitemap=site)


def test_a_list_that_may_be_short_says_so(ask, site):
    [page] = add_pages(site, "a")
    answered(page, False, "Crawled - currently not indexed")
    said = ask(site, "indexing/pages", need="sitemap-out")
    assert said["total_rows"] == 0 and "there can be more" in said["notes"][-1]
    assert "there can be more" not in str(ask(site, "indexing/pages", need="dropped"))


def test_a_page_google_gave_no_answer_for_is_told_from_one_not_asked_about(ask, site):
    page, _other = add_pages(site, "a", "b")
    own = {"workspace_id": page.workspace_id, "page": page, "address": page.address}
    PageIndex.objects.create(**own, tried=NOW, error=checking.BAD_ADDRESS)
    rows = ask(site, "indexing/pages", sort="address", direction="asc")["rows"]
    assert [(r["status"], r["checked"], r["error"]) for r in rows] == [
        ("unknown", None, "bad-address"),
        ("unknown", None, ""),
    ]
    assert rows[0]["tried"] and not rows[1]["tried"]
    PageIndex.objects.update(error=checking.NO_ANSWER)
    assert ask(site, "indexing/page", address=page.address)["error"] == "no-answer"


def test_core_web_vitals_keep_no_data_apart(ask, site, clicks, monkeypatch):
    fast, slow, none, _new = add_pages(site, "fast", "slow", "none", "new")
    clicks({fast: 60, slow: 30, none: 10})
    monkeypatch.setenv("GOOGLE_CRUX_API_KEY", "crux-sentinel-key")
    Schedule.objects.create(workspace_id=fast.workspace_id, kind=reading.JOB, subject=site, on=True, due=NOW)
    week = {"day": "2026-12-26", "lcp": 1800, "inp": 90, "cls": 0.02}
    measured(SiteVitals, fast.workspace_id, HOME.rstrip("/"), site_id=site, history=[week])
    measured(PageVitals, fast.workspace_id, fast.address, page=fast)
    measured(PageVitals, fast.workspace_id, slow.address, page=slow, lcp=4100)
    measured(PageVitals, fast.workspace_id, none.address, page=none, lcp=None, inp=None, cls=None)
    said = ask(site, "web-vitals")
    assert said["checking"] and said["origin"] == HOME.rstrip("/")
    assert (said["phone"]["state"], said["phone"]["history"]) == ("passes", [week])
    assert said["phone"]["pages"] == {"passes": 1, "fails": 1, "unsure": 0, "none": 1, "unknown": 1}
    assert said["phone"]["clicks"] == {"passes": 60, "fails": 30, "unsure": 0, "none": 10, "unknown": 0}
    assert said["desktop"]["state"] == "unknown" and said["desktop"]["pages"]["unknown"] == 4
    assert "no figures on phones for 1 of 4 pages" in said["notes"][0]
    listed = ask(site, "web-vitals/pages", sort="lcp")
    assert [(r["lcp"], r["ratings"]["lcp"]) for r in listed["rows"][:3]] == [
        (4100, "poor"),
        (1800, "good"),
        (None, ""),
    ]
    assert ask(site, "web-vitals/pages", state="fails", device="desktop")["total_rows"] == 0
    page = ask(site, "web-vitals/page", address=none.address)
    assert "may be fast or slow" in page["notes"][0] and "on desktops yet" in page["notes"][1]
    assert "sentinel" not in str(said) + str(listed) + str(page)


def test_when_checking_is_off_or_there_is_no_key_it_says_so(ask, site, monkeypatch):
    assert "no Google key" in ask(site, "web-vitals")["notes"][0]
    monkeypatch.setenv("GOOGLE_CRUX_API_KEY", "crux-sentinel-key")
    assert "Checking is off" in ask(site, "web-vitals/pages")["notes"][0]


def test_no_two_answers_share_a_name():
    """The published description has room for one of each name, and would leave the other out."""
    home: dict[str, set[str]] = {}
    for found in pkgutil.iter_modules(publicapi.__path__):
        module = importlib.import_module(f"publicapi.{found.name}")
        for name, thing in vars(module).items():
            if (
                isinstance(thing, type)
                and issubclass(thing, Schema)
                and thing.__module__.startswith("publicapi")
            ):
                home.setdefault(name, set()).add(thing.__module__)
    assert not {name: at for name, at in home.items() if len(at) > 1}


def test_only_the_workspaces_own_sites_and_only_who_may(ask, client, owner, site):
    add_pages(site, "a")
    other, user = make_workspace("other@example.com")
    _token, secret = ApiToken.issue(other, "theirs", user)
    for at in (*EVERY, *ONE):
        full = f"/api/v1/sites/{site}/{at}?address={HOME}a"
        assert client.get(full, headers={"Authorization": f"Bearer {secret}"}).status_code == 404
        assert client.get(full).status_code == 401
    # Only while whoever made it is an owner or an admin, as in the app.
    ours = Workspace.objects.exclude(id=other.id).get()
    Membership.objects.filter(organisation=ours.organisation).update(role="member")
    ask(site, "indexing", 401)


def test_a_change_long_ago_is_still_in_the_history(ask, site):
    [page] = add_pages(site, "a")
    answered(page, False, "Crawled - currently not indexed")
    IndexChange.objects.create(
        workspace_id=page.workspace_id,
        page=page,
        address=page.address,
        indexed=True,
        coverage="Submitted and indexed",
        seen=NOW - timedelta(days=400),
    )
    said = ask(site, "indexing/page", address=page.address)
    assert [c["status"] for c in said["history"]] == ["not-indexed", "indexed"]
    assert said["dropped"] is not None and "dropped" in said["needs"]
