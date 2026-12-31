"""Visits from AI tools beside what their crawlers read: docs/decisions/0193. Everything here is made up."""

from __future__ import annotations

import csv
import io

import pytest

from analytics.models import AnalyticsPart, Kind
from sites.models import PageUrl

from .test_analytics_screen import Held
from .test_crawler_ai_path import get, read  # noqa: F401 - a fixture
from .test_crawler_logs import site  # noqa: F401 - a fixture
from .test_crawler_public_api import ask  # noqa: F401 - a fixture
from .test_crawlers_screen import checked  # noqa: F401 - a fixture

# `Held` puts figures in without the locks an import takes.
pytestmark = [pytest.mark.django_db(transaction=True), pytest.mark.no_lock_order_check]
CHATGPT = ("chatgpt.com", "referral")


@pytest.fixture
def came(read):  # noqa: F811
    at, ids = read
    host = PageUrl.objects.get(page=ids["/au/a"]).key.split("/")[0]
    held = Held(at["id"])
    held.visit(3, "/au/a", host=host, source=CHATGPT, sessions=4)
    held.visit(4, "/au/a", host=host, source=("perplexity.ai", "referral"), sessions=2)
    held.visit(3, "/au/a", host=host, sessions=50)
    held.visit(3, "/au/a", host=host, source=("chatgpt.com", "cpc"), sessions=9)
    held.visit(3, "/au/c", host=host, source=CHATGPT, sessions=1)
    held.visit(3, "/au/not-a-page", host=host, source=CHATGPT, sessions=7)
    held.visit(45, "/au/b", host=host, source=CHATGPT, sessions=3)
    return at, ids, host, held


def visits(said: dict) -> dict:
    return {row["page"]: row["visits"] for row in said["rows"]}


def test_each_page_has_its_visits_from_ai_tools(owner, came):
    at, ids, _host, _held = came
    said = get(owner, at)
    # No ads, no other sources, and nothing from before the dates.
    assert visits(said) == {ids["/au/a"]: 6, ids["/au/b"]: 0, ids["/au/c"]: 1, ids["/au/d"]: 0}
    assert said["visits"] == {"state": "held", "missing": 0, "sessions": 7, "pages": 2}
    # They don't move a page to another step.
    assert said["steps"] == {"read": 1, "asked": 1, "never": 2}
    # Nor do the crawlers chosen change them.
    assert visits(get(owner, at, crawler="gptbot"))[ids["/au/c"]] == 1


def test_a_page_has_those_of_every_address_it_is_known_by(owner, came):
    at, ids, host, held = came
    page = PageUrl.objects.get(page=ids["/au/b"])
    PageUrl.objects.create(
        workspace=page.workspace, page=page.page, key=f"{host}/au/old", host=host, path="/au/old"
    )
    held.visit(5, "/au/b", host=host, source=CHATGPT, sessions=2)
    held.visit(5, "/au/old", host=host, source=CHATGPT, sessions=3)
    assert visits(get(owner, at))[ids["/au/b"]] == 5


def test_the_list_goes_by_visits_and_is_narrowed_to_those_with_any(owner, came):
    at, ids, _host, _held = came
    assert [r["page"] for r in get(owner, at, sort="visits")["rows"]][:2] == [ids["/au/a"], ids["/au/c"]]
    some = get(owner, at, visited="yes", step="never")
    assert [r["page"] for r in some["rows"]] == [ids["/au/c"]] and some["visits"]["sessions"] == 7
    assert set(visits(get(owner, at, visited="no"))) == {ids["/au/b"], ids["/au/d"]}


def test_visits_that_arent_known_are_never_none(owner, read):  # noqa: F811
    at, ids = read
    said = get(owner, at)
    assert said["visits"]["state"] == "none" and set(visits(said).values()) == {None}
    assert get(owner, at, visited="no")["rows"] == [] == get(owner, at, visited="yes")["rows"]
    assert "Visits" not in owner.get(f"/api/sites/{at['id']}/crawlers/ai.csv").content.decode()
    Held(at["id"])
    assert get(owner, at)["visits"] == {"state": "held", "missing": 0, "sessions": 0, "pages": 0}
    parts = AnalyticsPart.objects.filter(kind=Kind.SOURCE)
    parts.filter(day__in=parts.order_by("-day").values_list("day", flat=True)[:2]).delete()
    assert get(owner, at)["visits"]["missing"] == 2
    parts.delete()
    said = get(owner, at)
    assert said["visits"]["state"] == "absent" and set(visits(said).values()) == {None}


def test_the_download_has_them(owner, came):
    at, _ids, _host, _held = came
    said = owner.get(f"/api/sites/{at['id']}/crawlers/ai.csv").content.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(said)))
    assert [row["Visits from AI tools"] for row in rows] == ["6", "0", "1", "0"]


def test_the_public_api_has_them_and_says_when_it_cant_know(ask, came):  # noqa: F811
    at, _ids, _host, held = came
    path = f"/sites/{at['id']}/crawlers/ai"
    said = ask(path, visited="true", sort="visits")
    assert [r["visits"] for r in said["rows"]] == [6, 1]
    assert any("at least this many" in note for note in said["notes"])
    AnalyticsPart.objects.all().delete()
    said = ask(path)
    assert {r["visits"] for r in said["rows"]} == {None}
    assert any("no figures for them on these dates" in note for note in said["notes"])
    held.p.delete()
    assert any("no Google Analytics property" in note for note in ask(path)["notes"])
