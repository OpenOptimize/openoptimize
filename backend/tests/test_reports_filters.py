"""Filters on a report's rows: docs/decisions/0159. Everything here is made up."""

import json

import pytest

from filters import tree
from filters.rows import passing
from reports import registry

from .test_filters import (  # noqa: F401 - some are fixtures
    GUARD,
    fake,
    queries,
    said,
    site,
)
from .test_opportunities import CARS
from .test_reports import get
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

database = pytest.mark.django_db(transaction=True)
POSITIONS, MONTHS = "/searches-by-position", "/pages-by-month"


@database
def test_a_filter_finds_what_it_finds_in_search_console(owner, site):  # noqa: F811
    client = owner
    asked = {"compare": "none"}
    rows = client.get(f"/api/sites/{site}/performance/table", asked).json()["rows"]
    assert len(rows) == 5

    def value(row: dict, on: str):
        return row["name"] if on == "query" else row["now"][on]

    for part in [
        ("query", "contains", "GUARD"),
        ("query", "not_contains", "guard"),
        ("query", "starts_with", "gutter"),
        ("query", "ends_with", "guard"),
        ("query", "is", "Gutter guard"),
        ("query", "is_not", "gutter guard"),
        ("query", "matches", r"\bvs\b|^buy"),
        ("query", "not_matches", "gutter"),
        *(("query_is", "is", kind) for kind in ("question", "comparison", "buying", "near_me")),
        ("query_is", "is_not", "near_me"),
        ("query_words", "at_least", "4"),
        ("query_words", "at_most", "2.5"),
        ("query_words", "between", "3", "3"),
        ("clicks", "at_least", "6"),
        ("position", "between", "4", "20"),
        ("ctr", "at_least", "10"),
    ]:
        group = tree.read(json.dumps(said(part)), tree.CONSOLE)
        assert {r["name"] for r in passing(rows, group, value)} == queries(client, site, part), part
    both = said(("query", "contains", "guard"), ("clicks", "at_least", "6"))
    for join in ("all", "any"):
        group = tree.read(json.dumps({join: both}), tree.CONSOLE)
        found = {r["name"] for r in passing(rows, group, value)}
        assert found == queries(
            client, site, ("query", "contains", "guard"), ("clicks", "at_least", "6"), join=join
        )
    unknown = passing(
        [{"name": GUARD, "now": {"clicks": None}}], tree.read(json.dumps(both), tree.CONSOLE), value
    )
    assert unknown == []


@database
def test_filters_choose_rows_and_leave_the_headline(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site  # noqa: F811
    rows = [(FLIGHTS, "cheap flights", 4, 60, 6.0), (CARS, "cars", 9, 40, 2.0), (HOTELS, "rooms", 1, 30, 9)]
    hold(site, SITE, {NEWEST - DAY * n: rows for n in range(120)})
    whole = get(client, site, POSITIONS)
    assert {r["name"] for r in whole["rows"]} == {"cheap flights", "cars", "rooms"}

    def ask(report: str, *parts, **more) -> dict:
        return get(client, site, report, filters=json.dumps(said(*parts)), **more)

    some = ask(POSITIONS, ("query", "contains", "c"), ("position", "at_least", "4"))
    assert [r["name"] for r in some["rows"]] == ["cheap flights"] and some["total"] == 1
    assert some["card"] == whole["card"]
    # With what is typed in the search box as well.
    assert ask(POSITIONS, ("query", "contains", "c"), q="cars")["total"] == 1
    assert [r["name"] for r in ask(MONTHS, ("address", "starts_with", "/au/flights"))["rows"]] == [FLIGHTS]
    # A pattern Postgres can't read, and something this report hasn't got.
    refused = ask(POSITIONS, ("query", "matches", "(a"), status=400)
    assert refused["detail"]
    assert "can't be filtered by" in ask(MONTHS, ("query", "contains", "c"), status=400)["detail"]


@database
def test_each_report_can_be_filtered_by_what_it_offers(fixture_site):  # noqa: F811
    """A figure to filter by is one of its columns, or it would let nothing through."""
    client, site, _, _ = fixture_site  # noqa: F811
    rows = [(FLIGHTS, "flights", 4, 60, 6.0), (CARS, "cars", 9, 40, 2.0)]
    hold(site, SITE, {NEWEST - DAY * n: rows for n in range(120)})
    for report in registry.all_():
        said_ = get(client, site, f"/{report.key}")
        assert said_["report"]["filters"] == list(report.filters) and report.filters, report.key
        figures = {on for on in report.filters if tree.FIELDS[on][0] == tree.NUMBER} - {"query_words"}
        assert figures <= {c["key"] for c in said_["columns"]}, report.key
        for on in report.filters:
            low = [{"on": on, "operator": "at_least", "value": "0"}]
            text = [{"on": on, "operator": "not_contains", "value": "nothing has this"}]
            kind = [{"on": on, "operator": "is_not", "value": "near_me"}]
            part = {tree.NUMBER: low, tree.TEXT: text, tree.CHOICE: kind}[tree.FIELDS[on][0]]
            # A search nobody saw has no figures to be within a limit.
            total = get(client, site, f"/{report.key}", filters=json.dumps(part))["total"]
            assert total == said_["total"], (report.key, on)
