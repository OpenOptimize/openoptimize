"""Asking the public API which crawlers read a site: docs/decisions/0191. Every log here is made up."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest

from accounts.models import Membership, Workspace
from crawlers.models import CrawledAddress
from publicapi.models import ApiToken
from sites.models import PageUrl

from .test_crawler_logs import add_file, count, site  # noqa: F401 - fixtures
from .test_crawler_reading import GPTBOT, asked, text
from .test_crawlers_screen import BINGBOT, FAKE, ago, checked, pages  # noqa: F401 - fixtures
from .test_publicapi import make_workspace

pytestmark = pytest.mark.django_db(transaction=True)
OWN = ("/au/guides/gutter-cleaning-cost", "/au/roofs", "/au/quiet")
YESTERDAY = ago(1).date()


@pytest.fixture
def ask(client, owner):
    """Ask as an agent does: with a token and no session."""
    workspace = Workspace.objects.get()
    maker = Membership.objects.get(organisation=workspace.organisation).user
    _row, secret = ApiToken.issue(workspace, "Test", maker)

    def go(path: str, code: int = 200, /, **asks):
        said = client.get(f"/api/v1{path}", asks, HTTP_AUTHORIZATION=f"Bearer {secret}")
        assert said.status_code == code, said.content
        return said.json()

    return go


@pytest.fixture
def crawled(owner, site):  # noqa: F811
    lines = [
        asked("/au/guides/gutter-cleaning-cost", GPTBOT, ago(2)),
        asked("/au/guides/gutter-cleaning-cost", at=ago(3)),
        asked("/au/roofs", GPTBOT, ago(3), status=403),
        asked("/au/guides/cleaning-gutters-cost", GPTBOT, ago(4), status=404),
        asked("/au/a.png", at=ago(4)),
        asked("/au/roofs", at=ago(3), ip=FAKE),
        # In the days before these.
        asked("/au/roofs", at=ago(35)),
        asked("/au/roofs", at=ago(60)),
    ]
    add_file(owner, site, text(*lines))
    count()
    pages(site, *OWN)
    return f"/sites/{site['id']}"


def test_the_summary_says_who_came_and_what_is_missing(ask, crawled):
    said = ask(f"{crawled}/crawlers", compare="previous")
    assert said["state"] == "ready" and said["first"] == ago(60).date().isoformat()
    found = said["figures"]
    assert (found["start"], found["end"]) == ((YESTERDAY - timedelta(27)).isoformat(), YESTERDAY.isoformat())
    assert (found["requests"]["search"], found["requests"]["ai-training"]) == (1, 3)
    assert found["previous"]["search"] == 1 and len(found["missing"]) == 25
    rows = {one["id"]: one for one in found["crawlers"]}
    assert (rows["gptbot"]["requests"], rows["gptbot"]["previous"], rows["gptbot"]["errors"]) == (3, 0, 2)
    assert rows["googlebot"]["checks"] == {"verified": 1, "failed": 1, "unknown": 0}
    assert {(s["status"], s["requests"]) for s in found["statuses"]} == {(200, 2), (403, 1), (404, 1)}
    assert any("25 of these days" in note for note in found["notes"])
    # A day with nothing is not a zero.
    assert found["over_time"][-1]["requests"] is None
    assert ask("/sites")[0]["crawlers"] is True


def test_a_comparison_that_cant_be_made_is_never_swapped_for_another(ask, crawled):
    today = f"{ago(0).date()}_{ago(0).date()}"
    for compare, why in (
        ("last_year", "go back far"),
        ("2020-01-01_2020-01-28", "none of"),
        (today, "none of"),
    ):
        found = ask(f"{crawled}/crawlers", compare=compare)["figures"]
        assert found["compared_with"] is None and found["previous"] is None
        assert any(why in note for note in found["notes"])
    wide = ask(f"{crawled}/crawlers", compare="0001-01-01_9999-12-31")["figures"]
    assert "The days compared with are cut to those the log has." in wide["notes"]
    own = f"{ago(36).date()}_{ago(34).date()}"
    found = ask(f"{crawled}/crawlers", compare=own)["figures"]
    assert found["compared_with"] == {"start": own[:10], "end": own[11:]} and found["previous"]["search"] == 1
    ask(f"{crawled}/crawlers", 400, compare="2026-11-28_2026-11-01")


def test_dates_are_the_ones_asked_for_or_the_answer_says_they_were_cut(ask, crawled):
    start, end = ago(3).date().isoformat(), ago(3).date().isoformat()
    found = ask(f"{crawled}/crawlers", start=start, end=end)["figures"]
    assert (found["start"], found["end"], found["missing"]) == (start, end, [])
    cut = ask(f"{crawled}/crawlers", start="2020-01-01", end=ago(-5).date().isoformat())["figures"]
    assert (cut["start"], cut["end"]) == (ago(60).date().isoformat(), YESTERDAY.isoformat())
    assert cut["notes"][0].startswith("The dates are cut to")
    assert "is after" in ask(f"{crawled}/crawlers", 400, start=end, end="2026-01-01")["detail"]
    assert "only something" in ask(f"{crawled}/crawlers", 400, start="2020-01-01", end="2020-02-01")["detail"]


def test_dates_with_no_log_are_unknown_in_every_answer(ask, crawled):
    dates = {"start": ago(50).date().isoformat(), "end": ago(40).date().isoformat()}
    found = ask(f"{crawled}/crawlers", **dates)["figures"]
    assert found["requests"] is None and found["crawlers"] == []
    for which in ("pages", "not-found", "not-visited", "ai"):
        said = ask(f"{crawled}/crawlers/{which}", **dates)
        assert said["rows"] == [] and any("isn't known" in note for note in said["notes"])
    assert ask(f"{crawled}/crawlers/ai", **dates)["steps"] is None
    one = ask(f"{crawled}/crawlers/page", address="example.com/au/roofs", **dates)
    assert one["requests"] is None and one["failed"] is None and one["last_ever"]


def test_the_lists(ask, crawled):
    said = ask(f"{crawled}/crawlers/pages")
    assert [(r["address"], r["requests"], r["in_sitemap"]) for r in said["rows"]] == [
        (f"https://example.com{OWN[0]}", 2, True),
        ("https://example.com/au/guides/cleaning-gutters-cost", 1, False),
        ("https://example.com/au/roofs", 1, True),
    ]
    assert [r["status"] for r in ask(f"{crawled}/crawlers/pages", status="errors")["rows"]] == [404, 403]
    [lost] = ask(f"{crawled}/crawlers/not-found")["rows"]
    assert lost["closest"]["address"] == f"https://example.com{OWN[0]}"
    missed = ask(f"{crawled}/crawlers/not-visited")
    assert [r["address"] for r in missed["rows"]] == ["https://example.com/au/quiet"] and missed[
        "all_pages"
    ] == 3
    ai = ask(f"{crawled}/crawlers/ai")
    assert ai["steps"] == {"read": 1, "asked": 1, "never": 1}
    assert [r["address"] for r in ask(f"{crawled}/crawlers/ai", step="asked")["rows"]] == [
        "https://example.com/au/roofs"
    ]
    one = ask(f"{crawled}/crawlers/page", address="https://example.com/au/roofs")
    assert (one["requests"], one["failed"], [c["id"] for c in one["crawlers"]]) == (1, 1, ["gptbot"])
    assert {r["check"] for r in one["latest"]} == {"verified", "failed", "unknown"}
    ask(f"{crawled}/crawlers/page", 404, address="https://example.com/never")
    assert "`address`" in ask(f"{crawled}/crawlers/page", 400)["detail"]


def test_rows_past_the_last_are_none_and_not_the_last_page_again(ask, crawled):
    for which, total in (("pages", 3), ("not-visited", 1), ("ai", 3), ("not-found", 1)):
        first = ask(f"{crawled}/crawlers/{which}", limit=1)
        assert len(first["rows"]) == 1 and first["total_rows"] == total
        assert ask(f"{crawled}/crawlers/{which}", limit=2, offset=total)["rows"] == []
    every = [ask(f"{crawled}/crawlers/pages", limit=1, offset=n)["rows"][0]["address"] for n in range(3)]
    assert len(set(every)) == 3


def test_what_a_list_cant_use_is_refused_and_named(ask, crawled):
    assert "`crawlr`" in ask(f"{crawled}/crawlers", 400, crawlr="gptbot")["detail"]
    # These would be ignored, and the figures taken for an answer.
    assert "`compare`" in ask(f"{crawled}/crawlers/ai", 400, compare="previous")["detail"]
    assert "`check`" in ask(f"{crawled}/crawlers/page", 400, address="a.example/", check="all")["detail"]
    ask(f"{crawled}/crawlers/ai", 422, kind="search")
    ask(f"{crawled}/crawlers/ai", 400, crawler="googlebot")
    ask(f"{crawled}/crawlers", 400, crawler="made-up")
    assert "kind `search`" in ask(f"{crawled}/crawlers", 400, kind="search", crawler="gptbot")["detail"]
    assert (
        "kind `ai-answers`"
        in ask(f"{crawled}/crawlers/ai", 400, kind="ai-answers", crawler="gptbot")["detail"]
    )
    assert ask(f"{crawled}/crawlers", kind="ai", crawler="gptbot")["figures"]["requests"]["ai-training"] == 3
    assert "`kind` once" in ask(f"{crawled}/crawlers", 400, kind=["search", "ai"])["detail"]


def test_before_anything_has_come(ask, site):  # noqa: F811
    at = f"/sites/{site['id']}"
    assert ask(f"{at}/crawlers") == {"state": "none", "first": None, "newest": None, "figures": None}
    assert "yet" in ask(f"{at}/crawlers/pages", 400)["detail"]
    assert ask("/sites")[0]["crawlers"] is False


def test_only_an_owner_or_admin_of_the_same_workspace(client, crawled, owner):
    workspace = Workspace.objects.get()
    maker = Membership.objects.get(organisation=workspace.organisation)
    _row, mine = ApiToken.issue(workspace, "Mine", maker.user)
    other, user = make_workspace("other@example.com")
    _row, secret = ApiToken.issue(other, "Other", user)
    for path in ("", "/pages", "/ai", "/not-found", "/not-visited", "/page?address=example.com/"):
        said = client.get(f"/api/v1{crawled}/crawlers{path}", HTTP_AUTHORIZATION=f"Bearer {secret}")
        assert said.status_code == 404
        # The same as for one that never was.
        gone = client.get(f"/api/v1/sites/{uuid4()}/crawlers{path}", HTTP_AUTHORIZATION=f"Bearer {secret}")
        assert gone.json() == said.json()
    maker.role = Membership.Role.MEMBER
    maker.save()
    said = client.get(f"/api/v1{crawled}/crawlers", HTTP_AUTHORIZATION=f"Bearer {mine}")
    assert said.status_code in (401, 403)


def test_a_page_is_found_however_its_address_is_typed(ask, owner, site):  # noqa: F811
    lines = [
        asked("/au/roofs", GPTBOT, ago(2)),
        asked("/au/caf%C3%A9", GPTBOT, ago(2)),
        asked("/au/search?q=gutters", GPTBOT, ago(2)),
        asked("/au/old", GPTBOT, ago(2)),
    ]
    add_file(owner, site, text(*lines))
    count()
    found = pages(site, "/au/roofs", "/au/quiet", "/")
    home = PageUrl.objects.get(page=found["/au/roofs"])
    PageUrl.objects.create(
        workspace=home.workspace, page=home.page, key="example.com/au/old", host="example.com", path="/au/old"
    )
    at = f"/sites/{site['id']}/crawlers/page"
    for typed in (
        "example.com/au/roofs",
        "HTTPS://EXAMPLE.com:443/au/roofs#top",
        "http://example.com/au/old",
    ):
        assert ask(at, address=typed)["requests"] == 2, typed
    for typed in ("https://example.com", "Example.com/au/quiet"):
        assert ask(at, address=typed)["requests"] == 0, typed
    for typed in ("/au/café", "/au/caf%c3%a9", "/au/caf%C3%A9"):
        assert ask(at, address=f"example.com{typed}")["address"] == "https://example.com/au/caf%C3%A9"
    said = ask(at, address="https://example.com/au/search?q=roofs")
    assert said["requests"] == 1 and any("aren't kept" in note for note in said["notes"])
    pages(site, "/au/item?p=12")
    add_file(owner, site, text(asked("/au/item?p=13", GPTBOT, ago(2))), name="b.log")
    count()
    said = ask(at, address="example.com/au/item?p=12")
    assert said["requests"] == 0 and any("may have been for it" in note for note in said["notes"])
    ask(at, 404, address="example.com/au/cafe")
    ask(at, 404, address="/au/roofs")


def test_a_status_is_said_to_be_of_the_last_one_answered_so(ask, crawled):
    said = ask(f"{crawled}/crawlers/pages", status="403")
    assert any("answered otherwise since" in " ".join(note.split()) for note in said["notes"])
    assert not any("answered" in note for note in ask(f"{crawled}/crawlers/pages")["notes"])


def test_requests_kept_only_in_the_totals_are_never_a_no(ask, crawled):
    CrawledAddress.objects.filter(path="/au/roofs").update(host="", path="")
    for which in ("", "/pages", "/ai", "/not-visited", "/page?address=example.com/au/quiet"):
        said = ask(f"{crawled}/crawlers{which}")
        said = said if which else said["figures"]
        assert any("than are kept apart" in note for note in said["notes"]), which


def test_a_log_younger_than_the_dates_says_so(ask, owner, site):  # noqa: F811
    add_file(owner, site, text(asked("/au/a", GPTBOT, ago(3))))
    count()
    assert "fewer than 28 days" in ask(f"/sites/{site['id']}/crawlers")["figures"]["notes"][0]
