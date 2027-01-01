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
from .test_reports_rank_tracking import follow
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
    # What isn't known isn't 0, which would be at most 6.
    few = tree.read(json.dumps(said(("clicks", "at_most", "6"))), tree.CONSOLE)
    assert passing([{"name": GUARD, "now": {"clicks": None}}], few, value) == []
    assert passing([{"name": GUARD, "now": {"clicks": 0}}], few, value)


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
def test_capitals_and_spaces_of_other_languages_are_as_in_search_console(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site  # noqa: F811
    texts = ["straße köln", "strasse", "ΟΔΟΣ", "οδοσ", "οδος", "İzmir", "ﬁn", "a\xa0b c", "50% off", "a_b"]
    hold(site, SITE, {NEWEST - DAY * n: [(FLIGHTS, t, 1, 60, 6.0) for t in texts] for n in range(60)})
    for part in [
        *(("query", "contains", word) for word in ("ss", "SS", "ß", "STRASSE", "οδοσ", "i", "fi", "0%", "_")),
        *(("query", "is", word) for word in ("straße", "STRASSE", "οδος", "ΟΔΟΣ", "izmir", "İZMIR")),
        ("query", "not_contains", "ss"),
        ("query", "starts_with", "STRAß"),
        ("query", "ends_with", "ς"),
        ("query_words", "at_least", "3"),
        ("query_words", "at_most", "2"),
    ]:
        rows = get(client, site, POSITIONS, filters=json.dumps(said(part)))["rows"]
        assert {r["name"] for r in rows} == queries(client, site["id"], part), part


def every_report(of: dict) -> None:
    """Something for each report to find."""
    days = {NEWEST - DAY * n: [(FLIGHTS, "quiet", 0, 1, 1.0)] for n in range(28 * 6)}
    months = {FLIGHTS: [900, 300, 500, 400, 300, 300], HOTELS: [50, 52, 200, 90, 80, 80], CARS: [100] * 6}
    for page, found in months.items():
        for n, clicks in enumerate(found):
            days[NEWEST - DAY * (1 + 28 * n)].append((page, "found", clicks, clicks * 10, 5.0))
    for n in range(28):
        first, second = (FLIGHTS, HOTELS) if n % 2 else (HOTELS, FLIGHTS)
        days[NEWEST - DAY * n] += [(first, "trips", 0, 30, 8.0), (second, "trips", 0, 10, 9.0)]
    days[NEWEST] += [*((FLIGHTS, f"flight {n}", 20, 200, 3.0) for n in range(12)), (CARS, "low", 2, 900, 3.0)]
    days[NEWEST - DAY * 40] += [("https://example.com/au/gone", "lost", 4, 90, 7.0)]
    hold(of, SITE, days)


@database
def test_each_report_can_be_filtered_by_what_it_offers(fixture_site):  # noqa: F811
    """A figure to filter by is one of its columns, or it would let nothing through."""
    client, site, _, _ = fixture_site  # noqa: F811
    every_report(site)
    follow(client, site, "found", "nobody saw this")
    # Other areas' reports say nothing, and have no Filters button.
    searched = [report for report in registry.all_() if report.filters]
    assert len(searched) == 12
    for report in searched:
        whole = get(client, site, f"/{report.key}")
        rows = whole["rows"]
        assert rows and whole["total"] == len(rows), report.key
        assert whole["report"]["filters"] == list(report.filters), report.key
        for on in report.filters:
            kind = tree.FIELDS[on][0]
            if kind == tree.NUMBER and on != "query_words":
                assert on in {c["key"] for c in whole["columns"]}, (report.key, on)
                part = (on, "at_most", "1000000")
                known = sum(row["values"][on] is not None for row in rows)
                # The search that nobody saw has no figures, which isn't 0.
                assert known == len(rows) - (report.key == "rank-tracking"), (report.key, on)
            else:
                part = {
                    tree.NUMBER: (on, "at_least", "1"),
                    tree.TEXT: (on, "not_contains", "nothing has this"),
                    tree.CHOICE: (on, "is_not", "near_me"),
                }[kind]
                known = len(rows)
            total = get(client, site, f"/{report.key}", filters=json.dumps(said(part)))["total"]
            assert total == known, (report.key, on)
