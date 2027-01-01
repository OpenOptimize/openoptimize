"""How far each page got with AI tools: docs/decisions/0189. Every log here is made up."""

from __future__ import annotations

import csv
import io

import pytest

from sites.models import Page, PageUrl

from .test_crawler_logs import add_file, count, site  # noqa: F401 - fixtures
from .test_crawler_reading import GPTBOT, asked, text
from .test_crawlers_screen import FAKE, ago, checked, pages  # noqa: F401 - fixtures

pytestmark = pytest.mark.django_db(transaction=True)
CLAUDE = "Mozilla/5.0 (compatible; Claude-SearchBot/1.0)"


@pytest.fixture
def read(owner, site):  # noqa: F811
    lines = [
        asked("/au/a", GPTBOT, ago(2)),
        asked("/au/a", GPTBOT, ago(3)),
        asked("/au/a", CLAUDE, ago(4), status=304),
        asked("/au/b", GPTBOT, ago(3), status=403),
        asked("/au/b", GPTBOT, ago(4), status=301),
        # Only a search engine, or someone passing for an AI crawler, came to these.
        asked("/au/c", at=ago(2)),
        asked("/au/d", GPTBOT, ago(2), ip=FAKE),
    ]
    add_file(owner, site, text(*lines))
    count()
    return site, pages(site, "/au/a", "/au/b", "/au/c", "/au/d")


def get(client, at: dict, more: str = "", **asks) -> dict:
    said = client.get(f"/api/sites/{at['id']}/crawlers/ai{more}", asks)
    assert said.status_code == 200, said.content
    return said.json()


def test_each_page_is_read_asked_for_or_never_asked_for(owner, read):
    at, ids = read
    said = get(owner, at)
    assert said["steps"] == {"read": 1, "asked": 1, "never": 2}
    rows = {row["page"]: row for row in said["rows"]}
    first = rows[ids["/au/a"]]
    assert (first["step"], first["reads"], first["asks"], first["status"], first["of"]) == (
        "read",
        3,
        3,
        200,
        2,
    )
    assert [c["id"] for c in first["crawlers"]] == ["gptbot", "claude-searchbot"]
    second = rows[ids["/au/b"]]
    assert (second["step"], second["reads"], second["asks"], second["status"]) == ("asked", 0, 2, 403)
    assert rows[ids["/au/c"]]["step"] == rows[ids["/au/d"]]["step"] == "never"
    assert [row["page"] for row in said["rows"]][:2] == [ids["/au/a"], ids["/au/b"]]


def test_it_is_only_ever_about_ai(owner, read):
    at, _ids = read
    assert get(owner, at, kind="search")["steps"]["read"] == 1
    assert get(owner, at, kind="ai-answers")["steps"] == {"read": 1, "asked": 0, "never": 3}
    assert get(owner, at, check="failed")["steps"] == {"read": 1, "asked": 0, "never": 3}
    for more in ({}, {"kind": "ai"}, {"kind": "search"}):
        said = owner.get(f"/api/sites/{at['id']}/crawlers/ai", {"crawler": "googlebot", **more})
        assert said.status_code == 400 and "isn't an AI crawler" in said.json()["detail"]


def test_the_list_is_narrowed_and_the_steps_stay_whole(owner, read):
    at, ids = read
    said = get(owner, at, step="never", q="/au/d")
    assert [row["page"] for row in said["rows"]] == [ids["/au/d"]]
    assert said["total"] == 1 and sum(said["steps"].values()) == 4


def test_a_page_read_at_an_address_it_had_before_was_read(owner, read):
    at, ids = read
    add_file(owner, at, text(asked("/au/old-c", GPTBOT, ago(5))), name="b.log")
    count()
    page = Page.objects.get(id=ids["/au/c"])
    PageUrl.objects.create(
        workspace=page.workspace, page=page, key="example.com/au/old-c", host="example.com", path="/au/old-c"
    )
    row = next(r for r in get(owner, at)["rows"] if r["page"] == ids["/au/c"])
    assert (row["step"], row["reads"]) == ("read", 1)


def test_dates_with_no_log_say_nothing_of_any_page(owner, read):
    at, _ids = read
    day = ago(4).date().isoformat()
    add_file(owner, at, text(asked("/au/a", GPTBOT, ago(60))), name="c.log")
    count()
    hole = f"{ago(40).date().isoformat()}_{ago(30).date().isoformat()}"
    assert get(owner, at, range=hole) == {
        "rows": [],
        "total": 0,
        "steps": None,
        "visits": {
            "state": "none",
            "complete": False,
            **dict.fromkeys(
                ("missing", "unfinished", "sampled", "held_back", "rolled_up", "sessions", "pages"), 0
            ),
        },
        "page": 1,
        "page_size": 50,
    }
    assert get(owner, at, range=f"{day}_{day}")["steps"]["read"] == 1


def test_it_can_be_taken_away(owner, read):
    at, _ids = read
    said = owner.get(f"/api/sites/{at['id']}/crawlers/ai.csv?step=read")
    rows = list(csv.DictReader(io.StringIO(said.content.decode("utf-8-sig"))))
    assert [(r["Address"], r["Step"], r["Times read"]) for r in rows] == [
        ("https://example.com/au/a", "read", "3")
    ]
