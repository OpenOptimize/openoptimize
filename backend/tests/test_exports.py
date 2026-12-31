"""The Sites tables as CSV and Excel: docs/decisions/0231."""

import csv
import io
import json
import zipfile
from datetime import UTC, date, datetime, time
from xml.etree import ElementTree

import pytest

from accounts.models import Workspace
from filters import tree
from googledata import exports, ideas
from googledata.models import Property, SearchDay, SearchPart
from sharing import tables
from sharing.tables import Column, Sheet
from sites.models import DismissedIdea

from .test_performance_screen import BEFORE, D2, DAY, GUIDE, asked_never, fake, get, own_page, site  # noqa: F401 - fixtures

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def cells(file: bytes, sheet: int = 1) -> list[list[str]]:
    """What is in each cell, with `=` before anything Excel would work out."""
    book = zipfile.ZipFile(io.BytesIO(file))
    root = ElementTree.fromstring(book.read(f"xl/worksheets/sheet{sheet}.xml"))
    shared = []
    if "xl/sharedStrings.xml" in book.namelist():
        strings = ElementTree.fromstring(book.read("xl/sharedStrings.xml"))
        shared = ["".join(t.text or "" for t in si.iter(f"{NS}t")) for si in strings]
    rows = []
    for row in root.iter(f"{NS}row"):
        found = []
        for c in row:
            value = "".join(t.text or "" for t in c.iter() if t.tag in (f"{NS}t", f"{NS}v"))
            if c.find(f"{NS}f") is not None:
                value = "=" + value
            found.append(shared[int(value)] if c.get("t") == "s" else value)
        rows.append(found)
    return rows


@pytest.mark.parametrize(
    "text",
    [
        "=1+1",
        "+1",
        "-1",
        "@SUM(A1)",
        " =1+1",
        "\u200b=1",
        "\u00a0=1",
        "＝1+1",
        "\ttab",
    ],
)
def test_text_that_would_run_never_does(text):
    assert tables.safe(text) == f"'{text}"


@pytest.mark.parametrize("text", ["", "a=1", " spaced", "2-1", "é", "'=1"])
def test_other_text_is_left_alone(text):
    assert tables.safe(text) == text


@pytest.mark.parametrize(
    "text",
    [
        "a;=1+1",
        "a; =1;b",
        'a;"=1+1',
        'a;"" =1+1',
        "a\t=1",
        "a\r\n=1",
        "\t=1",
        "\r=1",
        "\n=1",
        'a";=1',
        ";;-1",
        "x,=1;+2",
    ],
)
def test_no_part_of_a_text_runs_wherever_the_cells_are_parted(text):
    """In much of the world that is at `;`, and a quote holds only where a cell begins with it."""
    columns = [Column("Title"), Column("Address"), Column("Clicks", "count")]
    file = tables.csv_of(Sheet("A", columns, [["Guide", text, 3], [text, "x", 3]], [("Search", text)]))
    for parted in (",", ";", "\t"):
        for row in csv.reader(io.StringIO(file, newline=""), delimiter=parted):
            assert not [cell for cell in row if cell.strip().startswith(("=", "+", "-", "@"))], (parted, row)


def test_a_text_in_a_csv_is_quoted_where_it_has_to_be():
    sheet = Sheet("A", [Column("Query"), Column("Clicks", "count")], [["a;b", -3], ['say "hi"', None]])
    assert tables.csv_of(sheet) == 'Query,Clicks\r\n"a;b",-3\r\n"say ""hi""",\r\n'


def test_what_is_said_of_the_rows_comes_after_them():
    sheet = Sheet("A", [Column("Query")], [["a"]], [("Site", "=x")], ["Some, or all."])
    assert tables.csv_of(sheet).splitlines() == ["Query", "a", "", "Site,'=x", 'Note,"Some, or all."']


def test_excel_gets_numbers_dates_and_text():
    columns = [Column("Query"), Column("CTR", "percent"), Column("Day", "day")]
    file = tables.xlsx_of(
        Sheet("A/B", columns, [["=1+1", 0.05, date(2026, 11, 3)], ["x", None, None]], [("Site", "=y")])
    )
    assert cells(file) == [["Query", "CTR", "Day"], ["=1+1", "0.05", "46329"], ["x"]]
    assert cells(file, 2) == [["Site", "=y"]]
    # Neither is a formula, only text that looks like one.
    assert b"<f>" not in zipfile.ZipFile(io.BytesIO(file)).read("xl/worksheets/sheet1.xml")


def test_more_rows_than_excel_holds_go_on_another_sheet(monkeypatch):
    monkeypatch.setattr(tables, "ROWS_MAX", 2)
    file = tables.xlsx_of(Sheet("A", [Column("N", "count")], [[1], [2], [3]]))
    assert (cells(file), cells(file, 2)) == ([["N"], ["1"], ["2"]], [["N"], ["3"]])
    assert cells(tables.xlsx_of(Sheet("A", [Column("N")], []))) == [["N"]]


def test_a_file_name_is_plain():
    assert tables.file_name("Café “Zürich”\r\n", "pages") == "cafe-zurich-pages"
    assert tables.file_name("日本") == "export"


# --- the tables ---------------------------------------------------------------------------


def lines(client, site_id, path, **asked) -> list[str]:
    said = client.get(f"/api/sites/{site_id}/{path}", asked)
    assert said.status_code == 200, said.content
    return said.content.decode("utf-8-sig").splitlines()


@pytest.mark.django_db(transaction=True)
def test_both_files_say_the_same(owner, site):  # noqa: F811
    for by in ("queries", "pages", "countries", "devices", "dates"):
        text = lines(owner, site, "performance.csv", by=by)
        said = owner.get(f"/api/sites/{site}/performance.xlsx", {"by": by})
        assert said["Content-Type"].endswith("spreadsheetml.sheet")
        assert f"search-console-{by}-" in said["Content-Disposition"]
        rows = text.index("")
        assert (len(cells(said.content)), cells(said.content)[0]) == (rows, text[0].split(","))
        assert len(cells(said.content, 2)) == len(text) - rows - 1


@pytest.mark.django_db(transaction=True)
def test_a_file_says_what_was_asked_and_what_is_missing(owner, site):  # noqa: F811
    limit = json.dumps([{"on": "clicks", "operator": "at_least", "value": "1"}])
    text = lines(owner, site, "performance.csv", by="queries", q="gutter", country="aus", filters=limit)
    about = "\n".join(text[text.index("") :])
    for said in ("Dates,", "Compared with,", "Country,AU", "Search,gutter", "Filters,Clicks at least 1"):
        assert said in about
    assert "Google leaves rare searches out" in about
    # As on the screen, the dates follow the filters too.
    assert "Filters,Clicks at least 1" in lines(owner, site, "performance.csv", by="dates", filters=limit)


def test_filters_are_said_in_words():
    pasted = {"on": "query", "operator": "in", "values": [f"gutter {n}" for n in range(1200)]}
    mobile = {"on": "device", "operator": "is", "value": "mobile"}
    near = {"on": "query_is", "operator": "is_not", "value": "near_me"}
    fell = {"on": "clicks_change", "operator": "at_most", "value": "-1"}
    named = {"on": "name", "operator": "contains", "value": "gutter"}
    rate = {"on": "ctr", "operator": "between", "value": "1.1", "to": "7"}
    said = [
        ([named, rate], "Query contains gutter and CTR 1.1% to 7%"),
        (
            {"any": [mobile, {"all": [near, fell]}]},
            "Device is Mobile or (Kind of query isn’t Near me and Change in clicks at most -1)",
        ),
        ([pasted], "Query is any of 1,200 listed"),
        ([], ""),
    ]
    for asked, words in said:
        assert exports.filters(tree.read(json.dumps(asked), tree.CONSOLE, name="query")) == words


@pytest.mark.django_db(transaction=True)
def test_figures_google_never_gave_are_not_0(owner, site):  # noqa: F811
    SearchPart.objects.filter(kind__in=("own-query-split", "query-split")).delete()
    text = lines(owner, site, "performance.csv", by="queries", country="aus", device="mobile")
    assert text[1] == ""
    assert "That isn’t 0." in text[-1]


@pytest.mark.django_db(transaction=True)
def test_every_list_of_the_site_can_be_exported(owner, site):  # noqa: F811
    page = own_page(site, GUIDE)
    heads = {
        "pages": "Title,Address,Target keyword",
        "opportunities": "Title,Address,Target keyword,Keyword position,Why,Potential clicks",
        "ideas": "Query,Impressions,Position,Shown now,Title,Has a brief",
        f"pages/{page.id}/searches": "Query,Clicks,Impressions,CTR,Position",
    }
    for path, head in heads.items():
        assert lines(owner, site, f"{path}.csv")[0].startswith(head)
        book = owner.get(f"/api/sites/{site}/{path}.xlsx")
        assert cells(book.content)[0][0] == head.split(",")[0]


@pytest.mark.django_db(transaction=True)
def test_every_idea_is_in_the_file_not_only_a_page_of_them(owner, site, monkeypatch):  # noqa: F811
    monkeypatch.setattr("googledata.ideas_api.PAGE_SIZE", 1)
    made = [ideas.Idea(f"idea {n}", 10 + n, 12.0, None) for n in range(3)]
    monkeypatch.setattr(ideas, "found", lambda *a: list(made))
    DismissedIdea.objects.create(workspace=Workspace.objects.get(), site_id=site, keyword="idea 0")
    text = lines(owner, site, "ideas.csv")
    assert [row.split(",")[0] for row in text[1 : text.index("")]] == ["idea 2", "idea 1"]
    assert lines(owner, site, "ideas.csv", dismissed="true")[1].startswith("idea 0,")


def lose(source: str, when, *kinds: str) -> None:
    """A day whose figures split this way never came in."""
    SearchPart.objects.filter(source=source, day=when, kind__in=kinds).delete()


@pytest.mark.django_db(transaction=True)
def test_a_list_says_what_it_lacks_itself(owner, site):  # noqa: F811
    """Not what the site's totals lack, which can have days the list doesn't."""
    pages = ",".join(lines(owner, site, "performance.csv", by="pages", country="aus"))
    assert exports.SOME in pages
    lose("web", D2, "own-query-split", "query-split")
    asked = {"by": "queries", "country": "aus", "device": "mobile"}
    assert f"{tables.day(D2)} is missing" in ",".join(lines(owner, site, "performance.csv", **asked))
    assert "is missing" not in ",".join(lines(owner, site, "performance.csv", by="countries"))


@pytest.mark.django_db(transaction=True)
def test_a_pages_queries_say_what_their_own_kind_of_search_lacks(owner, site):  # noqa: F811
    page = own_page(site, GUIDE)
    path = f"pages/{page.id}/searches"
    SearchDay.objects.filter(day=D2).delete()
    assert f"{tables.day(D2)} is missing" in ",".join(lines(owner, site, f"{path}.csv"))
    assert "is missing" not in ",".join(lines(owner, site, f"{path}.csv", type="image"))
    # The other way about, and only in how searches are split.
    lose("image", BEFORE, "query")
    asked = {"type": "image", "range": f"{BEFORE}_{D2}"}
    assert f"{tables.day(BEFORE)} is missing" in ",".join(lines(owner, site, f"{path}.csv", **asked))
    assert owner.get(f"/api/sites/{site}/{path}.csv", {"type": "discover"}).status_code == 400


@pytest.mark.django_db(transaction=True)
def test_dates_nothing_came_in_for_are_empty_and_not_0(owner, site):  # noqa: F811
    page = own_page(site, GUIDE)
    SearchDay.objects.filter(day=BEFORE).delete()
    lose("web", BEFORE, "own-query")
    asked = {"range": f"{D2}_{D2}", "compare": f"{BEFORE}_{BEFORE}"}
    for path, more in (("performance", {"by": "pages"}), ("performance", {"by": "queries"}), ("pages", {})):
        [row] = [
            r
            for r in csv.DictReader(lines(owner, site, f"{path}.csv", **asked, **more))
            if GUIDE in r.values() or "gutter guard" in r.values()
        ]
        assert row["Clicks"] != "0"
        assert (row["Clicks before"], row["Impressions before"]) == ("", ""), (path, more)
    [row] = csv.DictReader(lines(owner, site, "pages.csv", range=f"{BEFORE}_{BEFORE}", compare="none")[:2])
    assert (row["Address"], row["Clicks"], row["Queries"]) == (page.address, "", "")


@pytest.mark.django_db(transaction=True)
def test_dates_nothing_came_in_for_are_unknown_on_the_screens_too(owner, site):  # noqa: F811
    page = own_page(site, GUIDE)
    # The import that reached these stopped short, and the one after it went back a month only.
    Property.objects.update(unbroken_since=None)
    early = datetime.combine(BEFORE + DAY * 3, time(20), UTC)
    SearchPart.objects.filter(kind="total", day__lte=BEFORE).update(imported=early)
    gone = sorted(asked_never(site, "web"))
    unknown, known = f"{gone[0]}_{gone[-1]}", f"{D2 - (gone[-1] - gone[0])}_{D2}"
    then = {"range": known, "compare": unknown}
    said = get(owner, site, **then)["chart"]
    assert (said["absent"], said["before"]) == (False, None) and said["now"]["clicks"]
    asked = get(owner, site, "/query", text="gutter guard", **then)
    assert asked["before"] is None and [row["before"] for row in asked["pages"]] == [None, None]
    [row] = owner.get(f"/api/sites/{site}/pages", then).json()["rows"]
    assert (row["id"], row["before"]) == (str(page.id), None) and row["now"]["clicks"]
    # The other way round: nothing is known of the dates themselves.
    then = {"range": unknown, "compare": known}
    assert get(owner, site, **then)["chart"]["absent"]
    for by in ("queries", "pages", "dates"):
        said = get(owner, site, "/table", by=by, **then)
        assert said["absent"], by
        file = ",".join(lines(owner, site, "performance.csv", by=by, **then))
        assert exports.ABSENT in file and GUIDE not in file and "gutter guard" not in file, by
    get(owner, site, "/query", 400, text="gutter guard", **then)
    [row] = owner.get(f"/api/sites/{site}/pages", then).json()["rows"]
    assert (row["now"], row["queries"]) == (None, None)


@pytest.mark.django_db(transaction=True)
def test_ideas_say_what_the_queries_lack_and_not_the_pages(owner, site):  # noqa: F811
    SearchDay.objects.filter(day=D2).delete()
    text = ",".join(lines(owner, site, "ideas.csv"))
    assert "is missing" not in text and exports.RARE_IDEAS in text
    lose("web", D2, "own-query")
    assert f"{tables.day(D2)} is missing" in ",".join(lines(owner, site, "ideas.csv"))
