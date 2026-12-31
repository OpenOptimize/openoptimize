"""What the Crawlers screen shows: docs/decisions/0187. Every log here is made up."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from accounts.models import Organisation, Workspace
from crawlers import counting
from crawlers.models import CrawledAddress, CrawlerLog, CrawlerRequest
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_crawler_logs import add_file, count, log, site  # noqa: F401 - fixtures
from .test_crawler_reading import GPTBOT, asked, text

pytestmark = pytest.mark.django_db(transaction=True)

TODAY = timezone.now().astimezone(UTC).date()
FAKE = "203.0.113.66"
BINGBOT = "Mozilla/5.0 (compatible; bingbot/2.0; +http://www.bing.com/bingbot.htm)"
KINDS = ("search", "ai-answers", "ai-training", "seo", "preview", "other")


def ago(days: int, minute: int = 0) -> datetime:
    """Noon so many days back, or for today a moment that has surely passed."""
    noon = datetime.combine(TODAY - timedelta(days=days), datetime.min.time(), UTC)
    return noon + timedelta(hours=12 if days else 0, minutes=minute)


@pytest.fixture(autouse=True)
def checked(monkeypatch):
    """One address stands for someone passing themselves off as a crawler. Google's and Bing's check out, and
    the rest can't be checked."""

    def check(requests):
        return [
            "failed" if r.ip == FAKE else "verified" if r.crawler in ("googlebot", "bingbot") else "none"
            for r in requests
        ]

    monkeypatch.setattr(counting, "check", check)


@pytest.fixture
def crawled(owner, site):  # noqa: F811
    """Five weeks of a site: search twice a day on one page, AI once a week, and a few oddities."""
    lines = []
    for day in range(1, 36):
        if day == 5:
            continue  # nothing came in
        lines += [asked("/au/a", at=ago(day)), asked("/au/b", at=ago(day, 5))]
        if day % 7 == 0:
            lines.append(asked("/au/a", GPTBOT, ago(day, 9)))
    lines += [
        asked("/au/gone", at=ago(2, 1), status=404),
        asked("/au/gone", at=ago(3, 1), status=200),
        asked("/au/app.js", at=ago(2, 2)),
        asked("/au/a", at=ago(2, 3), ip=FAKE),
        asked("/au/old", at=ago(35, 30)),
        asked("/au/a", at=ago(0)),
    ]
    add_file(owner, site, text(*lines))
    count()
    return site


def pages(site: dict, *paths: str) -> dict[str, str]:  # noqa: F811
    row, now = Site.objects.get(id=site["id"]), timezone.now()
    found = {}
    for path in paths:
        page = Page.objects.create(
            workspace=row.workspace,
            address=f"https://example.com{path}",
            title=f"Title of {path}",
            first_seen=now,
            last_seen=now,
        )
        PageUrl.objects.create(
            workspace=row.workspace, page=page, key=f"example.com{path}", host="example.com", path=path
        )
        SitePage.objects.create(workspace=row.workspace, site=row, page=page)
        found[path] = str(page.id)
    return found


def get(client, site: dict, more: str = "", answer=200, **asked_for) -> dict:  # noqa: F811
    said = client.get(f"/api/sites/{site['id']}/crawlers{more}", asked_for)
    assert said.status_code == answer, said.content
    return said.json()


def test_before_anything_comes_it_says_where_it_stands(owner, site):  # noqa: F811
    assert get(owner, site)["state"] == "none"
    assert "Nothing from a crawler" in get(owner, site, "/pages", answer=400)["detail"]
    send(owner, "post", f"/api/sites/{site['id']}/crawler-log")
    assert get(owner, site)["state"] == "waiting"
    assert send(owner, "get", f"/api/sites/{site['id']}/crawlers/address?at=example.com/x").status_code == 404


def test_only_owners_and_admins_see_it(owner, crawled, client):
    client.logout()
    assert client.get(f"/api/sites/{crawled['id']}/crawlers").status_code == 401


def test_the_chart_counts_whole_days_and_leaves_gaps(owner, crawled):
    said = get(owner, crawled, range="7")
    dates, chart = said["dates"], said["chart"]
    # Up to yesterday: today isn't over, and would look like a fall.
    assert dates["last"] == str(TODAY - timedelta(days=1))
    assert dates["period"] == {"start": str(TODAY - timedelta(days=7)), "end": dates["last"]}
    assert dates["empty"] == [str(TODAY - timedelta(days=5))]
    assert [p["now"] is None for p in chart["points"]] == [False, False, True, False, False, False, False]
    # 6 days of two, and the page that has gone, asked for twice. Not the script, nor the fake.
    assert chart["now"] == dict.fromkeys(KINDS, 0) | {"search": 14, "ai-training": 1}
    assert chart["before"]["search"] == 14
    assert sum(p["now"]["search"] for p in chart["points"] if p["now"]) == 14


def test_a_long_range_is_drawn_by_the_week(owner, site):  # noqa: F811
    add_file(owner, site, text(*[asked("/au/a", at=ago(day)) for day in (1, 2, 120)]))
    count()
    points = get(owner, site, range="all")["chart"]["points"]
    assert {(date.fromisoformat(p["end"]) - date.fromisoformat(p["start"])).days for p in points[1:]} == {6}
    assert points[-1]["now"]["search"] == 2 and points[-1]["part"]
    assert points[3]["now"] is None


def test_the_first_day_is_shown_while_it_is_all_there_is(owner, site):  # noqa: F811
    add_file(owner, site, asked("/au/a", at=ago(0)).encode())
    count()
    said = get(owner, site)
    assert said["dates"]["last"] == str(TODAY) and said["chart"]["now"]["search"] == 1


def test_who_came_and_whether_it_was_them(owner, crawled):
    said = get(owner, crawled, range="7")
    google, gpt = said["crawlers"]
    assert (google["id"], google["maker"], google["kind"]) == ("googlebot", "Google", "search")
    assert (google["now"], google["pages"], google["errors"]) == (14, 3, 1)
    assert google["checks"] == {"verified": 14, "failed": 1, "none": 0}
    assert (gpt["now"], gpt["checks"]["none"]) == (1, 1)
    assert [c["id"] for c in said["known"]] == ["googlebot", "gptbot"]
    fakes = get(owner, crawled, range="7", check="failed")
    assert [(c["id"], c["now"]) for c in fakes["crawlers"]] == [("googlebot", 1)]
    assert get(owner, crawled, range="7", check="all")["chart"]["now"]["search"] == 15
    assert get(owner, crawled, range="7", check="verified")["chart"]["now"]["ai-training"] == 0


def test_when_nearly_everything_fails_the_log_is_doubted(owner, site):  # noqa: F811
    add_file(
        owner,
        site,
        text(*[asked("/au/a", at=ago(1, n), ip=FAKE if n else "192.0.2.10") for n in range(20)]),
    )
    count()
    assert get(owner, site)["suspect"]


def test_status_codes_and_the_pages_behind_them(owner, crawled):
    said = get(owner, crawled, range="7")["statuses"]
    assert [(s["status"], s["now"], s["before"], s["pages"]) for s in said] == [
        (200, 14, 15, 3),
        (404, 1, 0, 1),
    ]
    for status in ("404", "4", "errors"):
        rows = get(owner, crawled, "/pages", range="7", status=status)["rows"]
        assert [(r["at"], r["now"], r["status"]) for r in rows] == [("example.com/au/gone", 1, 404)]
    assert owner.get(f"/api/sites/{crawled['id']}/crawlers/pages?status=nope").status_code == 422


def test_pages_with_who_came_when_and_the_last_answer(owner, crawled):
    own = pages(crawled, "/au/a")
    said = get(owner, crawled, "/pages", range="7")
    assert said["total"] == 3
    a, b, gone = said["rows"]
    assert (a["at"], a["now"], a["before"]) == ("example.com/au/a", 7, 8)
    assert (a["page"], a["title"], b["page"]) == (own["/au/a"], "Title of /au/a", None)
    assert ([c["name"] for c in a["crawlers"]], a["of"]) == (["Googlebot", "GPTBot"], 2)
    # A 200 first and then a 404: the last answer, and not the lowest or the most given.
    assert (gone["status"], gone["now"]) == (404, 2)
    assert datetime.fromisoformat(gone["last"]) == ago(2, 1)


def test_the_list_is_searched_sorted_and_narrowed(owner, crawled):
    def found(**asked_for) -> list[str]:
        rows = get(owner, crawled, "/pages", range="7", **asked_for)["rows"]
        return [r["at"].removeprefix("example.com/au/") for r in rows]

    assert found(q="https://example.com/au/b") == ["b"]
    assert found(q="100%_") == []
    assert found(files="true", q="app") == ["app.js"]
    assert found(kind="ai-training") == ["a"] and found(crawler="gptbot") == ["a"]
    assert found(sort="address") == ["a", "b", "gone"]
    assert found(sort="last", direction="asc") == ["gone", "a", "b"]
    assert found(page="9") == ["a", "b", "gone"]
    assert "isn't one" in get(owner, crawled, crawler="nobody", answer=400)["detail"]


def test_pages_no_crawler_asked_for(owner, crawled):
    pages(crawled, "/au/a", "/au/old", "/au/never")
    said = get(owner, crawled, "/missed")
    assert (said["total"], said["all"]) == (2, 3)
    assert [(r["at"], r["last"]) for r in said["rows"]] == [
        ("example.com/au/never", None),
        ("example.com/au/old", str(TODAY - timedelta(days=35))),
    ]
    assert get(owner, crawled, "/missed", kind="ai-answers")["total"] == 3
    assert get(owner, crawled, "/missed", kind="ai-training")["total"] == 2
    assert get(owner, crawled, "/missed", q="never")["total"] == 1


def test_a_page_asked_for_by_an_address_it_had_before_was_asked_for(owner, crawled):
    own = pages(crawled, "/au/new")
    page = Page.objects.get(id=own["/au/new"])
    PageUrl.objects.create(
        workspace=page.workspace, page=page, key="example.com/au/b", host="example.com", path="/au/b"
    )
    assert get(owner, crawled, "/missed")["total"] == 0
    said = get(owner, crawled, "/address", page=own["/au/new"], range="7")
    assert said["history"]["requests"] == 6


def test_one_page_shows_its_history_beside_its_own_row(owner, crawled):
    own = pages(crawled, "/au/a")
    by_page = get(owner, crawled, "/address", page=own["/au/a"], range="7")
    by_address = get(owner, crawled, "/address", at="example.com/au/a", range="7")
    assert by_page == by_address
    alone = get(owner, crawled, "/address", page=own["/au/a"], range="7", only_history="true")
    assert (alone["row"], alone["history"]) == (None, by_page["history"])
    history = by_page["history"]
    assert by_page["row"]["title"] == "Title of /au/a"
    assert (history["requests"], history["failed"]) == (7, 1)
    assert [(c["name"], c["requests"]) for c in history["crawlers"]] == [("Googlebot", 6), ("GPTBot", 1)]
    assert len(history["points"]) == 7 and len(history["latest"]) == 20
    # The last of all is today's, though the dates end yesterday.
    assert datetime.fromisoformat(history["last"]) == ago(0)
    CrawlerRequest.objects.all().delete()
    assert get(owner, crawled, "/address", page=own["/au/a"])["history"]["latest"] == []


def test_an_address_that_is_no_page_of_the_site_has_a_history_too(owner, crawled):
    said = get(owner, crawled, "/address", at="https://example.com/au/gone", range="7")
    assert (said["row"], said["address"]) == (None, "https://example.com/au/gone")
    assert [r["status"] for r in said["history"]["latest"]] == [404, 200]
    get(owner, crawled, "/address", at="example.com/au/nowhere", answer=404)


@pytest.mark.parametrize(
    ("by", "rows", "first"),
    [
        ("crawlers", 2, "Googlebot"),
        ("pages", 3, ""),
        ("statuses", 2, "200"),
        ("missed", 1, "Title of /au/never"),
    ],
)
def test_each_list_can_be_taken_away(owner, crawled, by, rows, first):
    pages(crawled, "/au/never")
    said = owner.get(f"/api/sites/{crawled['id']}/crawlers.csv?by={by}&range=7")
    table = list(csv.reader(io.StringIO(said.content.decode("utf-8-sig"))))
    assert (len(table) - 1, table[1][0]) == (rows, first)
    assert {len(row) for row in table} == {len(table[0])}


def test_another_workspaces_figures_are_never_there(owner, crawled):
    organisation = Organisation.objects.create(name="Other")
    other = Workspace.objects.create(organisation=organisation, name="Other")
    theirs = Site.objects.create(workspace=other, name="Theirs", home="https://example.com/", is_default=True)
    log_ = CrawlerLog.objects.create(workspace=other, site=theirs)
    at = CrawledAddress.objects.create(
        workspace=other, log=log_, digest=uuid4(), host="example.com", path="/theirs", page=True
    )
    page = Page.objects.create(
        workspace=other,
        address="https://example.com/theirs",
        first_seen=timezone.now(),
        last_seen=timezone.now(),
    )
    for asks in ("", "/pages", "/missed", "/address"):
        said = {"at": f"{at.host}{at.path}"} if asks == "/address" else {}
        assert get(owner, {"id": theirs.id}, asks, answer=404, **said)
    # Nor through this one's own site.
    get(owner, crawled, "/address", answer=404, at=f"{at.host}{at.path}")
    get(owner, crawled, "/address", answer=404, page=page.id)


def test_dates_with_no_log_have_no_figures_rather_than_zeros(owner, site):  # noqa: F811
    lines = [asked("/au/a", at=ago(day)) for day in (*range(2, 12), 120)]
    add_file(owner, site, text(*lines))
    count()
    pages(site, "/au/z")
    said = owner.get(f"/api/sites/{site['id']}/crawlers").json()
    # The four weeks before these have nothing, so they aren't compared with.
    assert said["dates"]["before"] is None and said["chart"]["before"] is None
    assert [c["before"] for c in said["crawlers"]] == [None]
    # The log stopped the day before yesterday, and that shows.
    assert said["dates"]["last"] == (TODAY - timedelta(days=1)).isoformat()
    assert said["chart"]["points"][-1]["now"] is None and said["dates"]["empty"][-1] == said["dates"]["last"]
    hole = f"range={TODAY - timedelta(days=60)}_{TODAY - timedelta(days=50)}"
    said = owner.get(f"/api/sites/{site['id']}/crawlers?{hole}").json()
    assert said["chart"]["now"] is None and said["crawlers"] == []
    said = owner.get(f"/api/sites/{site['id']}/crawlers/missed?{hole}").json()
    assert (said["rows"], said["total"], said["all"]) == ([], 0, 1)
    said = owner.get(f"/api/sites/{site['id']}/crawlers.csv?by=missed&{hole}")
    assert len(said.content.decode("utf-8-sig").splitlines()) == 1


def test_a_short_week_with_every_day_is_not_said_to_miss_any(owner, site):  # noqa: F811
    add_file(owner, site, text(*(asked("/au/a", at=ago(day)) for day in range(1, 101))))
    count()
    points = owner.get(f"/api/sites/{site['id']}/crawlers?range=all").json()["chart"]["points"]
    assert points[0]["start"] != points[0]["end"] and not any(p["part"] for p in points)


def test_both_kinds_of_ai_are_asked_for_at_once(owner, crawled):
    said = owner.get(f"/api/sites/{crawled['id']}/crawlers?kind=ai").json()
    assert [c["id"] for c in said["crawlers"]] == ["gptbot"]


def test_a_zero_byte_finds_nothing(owner, crawled):
    at = f"/api/sites/{crawled['id']}/crawlers"
    for asks in ("/pages?q=%00", "/missed?q=%00", ".csv?by=pages&q=%00"):
        assert owner.get(at + asks).status_code == 200
    assert owner.get(at + "/address?at=example.com/%00").status_code == 404


def test_a_page_of_a_site_with_no_log_has_no_history(owner, site):  # noqa: F811
    page = pages(site, "/au/z")["/au/z"]
    said = owner.get(f"/api/sites/{site['id']}/crawlers/address?page={page}&only_history=true&compare=none")
    assert said.status_code == 200 and said.json()["history"] is None


def test_an_export_has_what_the_list_has(owner, crawled):
    at = f"/api/sites/{crawled['id']}/crawlers"
    listed = owner.get(at + "/pages").json()["rows"]
    text_ = owner.get(at + ".csv?by=pages").content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text_)))
    assert [(r["Address"], int(r["Requests"]), int(r["Last status code"])) for r in rows] == [
        (r["address"], r["now"], r["status"]) for r in listed
    ]


def test_it_says_while_a_file_is_still_being_counted(owner, crawled):
    at = f"/api/sites/{crawled['id']}/crawlers"
    assert owner.get(at).json()["counting"] is False
    add_file(owner, crawled, text(asked("/au/n", at=ago(4))), name="more.log")
    assert owner.get(at).json()["counting"] is True


def test_a_log_that_stopped_has_no_figures_in_any_export(owner, site):  # noqa: F811
    add_file(owner, site, text(*(asked("/au/a", at=ago(day)) for day in range(9, 40))))
    count()
    at = f"/api/sites/{site['id']}/crawlers"
    said = owner.get(at + "?range=7").json()
    assert (said["crawlers"], said["statuses"], said["dates"]["before"]) == ([], [], None)
    assert said["dates"]["newest"] == (TODAY - timedelta(days=9)).isoformat()
    for by in ("crawlers", "statuses", "pages", "missed"):
        table = owner.get(f"{at}.csv?by={by}&range=7").content.decode("utf-8-sig").splitlines()
        assert len(table) == 1


def test_a_log_is_doubted_by_all_of_it_and_not_by_what_is_chosen(owner, site):  # noqa: F811
    fakes = [asked("/au/a", at=ago(2, n), ip=FAKE) for n in range(30)]
    real = [asked("/au/a", BINGBOT, ago(3, n)) for n in range(10)]
    add_file(owner, site, text(*fakes, *real))
    count()
    at = f"/api/sites/{site['id']}/crawlers"
    for asks in ("", "?check=failed", "?crawler=googlebot", "?kind=ai"):
        assert owner.get(at + asks).json()["suspect"] is False
    assert owner.get(at + f"?range={TODAY - timedelta(days=2)}_{TODAY - timedelta(days=1)}").json()["suspect"]


def test_addresses_past_the_most_are_still_in_the_totals(owner, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr(counting, "ADDRESSES_MAX", 1)
    add_file(owner, site, text(*(asked(p, at=ago(2)) for p in ("/au/a", "/au/b", "/au/c", "/au/d.png"))))
    count()
    at = f"/api/sites/{site['id']}/crawlers"
    for files, total in (("false", 3), ("true", 4)):
        said = owner.get(f"{at}?files={files}").json()
        assert (said["chart"]["now"]["search"], said["elsewhere"]) == (total, total)


def test_a_search_of_very_many_words_is_refused(owner, crawled):
    for list_ in ("/pages", "/missed"):
        assert get(owner, crawled, list_, answer=400, q="a " * 21)
        get(owner, crawled, list_, q="a " * 20)
