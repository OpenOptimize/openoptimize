"""The Sites tables as CSV and Excel: docs/decisions/0231."""

import csv
import io
import json
import zipfile
from datetime import UTC, date, datetime, time
from uuid import uuid4
from xml.etree import ElementTree

import pytest

from accounts.models import Workspace
from filters import tree
from filters.models import SiteGroup
from googledata import exports, figures, ideas, opportunities, query, sitepages
from googledata.models import (
    PageDay,
    Property,
    PropertyTotal,
    SearchAddress,
    SearchDay,
    SearchPart,
    SiteProperty,
    SourcePageDay,
)
from googledata.properties import google_today
from sharing import tables
from sharing.tables import Column, Sheet
from sites.addresses import page_key
from sites.limits import Limits
from sites.models import DismissedIdea, PageUrl, SiteScope

from .test_google_connection import connect
from .test_performance_screen import (  # noqa: F401 - fixtures
    BEFORE,
    D2,
    DAY,
    DAYS,
    FIRST,
    GUIDE,
    asked_never,
    fake,
    get,
    own_page,
    site,
)
from .test_search_console import WWW, fetch, site_for, use
from .test_site_links import make, screen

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


@pytest.mark.django_db
def test_filters_are_said_in_words(owner, site):  # noqa: F811
    workspace = Workspace.objects.get()
    group = SiteGroup.objects.create(
        workspace=workspace, site_id=site, kind="page", name="Service pages", rules=[]
    )
    inside = {"on": "page_group", "operator": "is", "value": str(group.id)}
    brand = {"on": "branded", "operator": "is", "value": "no"}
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
        ([inside, brand], "Page group is Service pages and Branded is No"),
        ([], ""),
    ]
    for asked, words in said:
        assert exports.filters(workspace, site, tree.read(json.dumps(asked), tree.CONSOLE, "query")) == words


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
    lose("web", BEFORE, "own-query-split", "query-split")
    asked = {"by": "queries", "country": "aus", "device": "mobile"}
    assert f"{tables.day(BEFORE)} is missing" in ",".join(lines(owner, site, "performance.csv", **asked))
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
def test_dates_nothing_came_in_for_are_unknown_on_the_screens_too(owner, fake):  # noqa: F811
    connect(owner, fake)
    # Leave room for a gap even when the latest import looks back 31 days.
    older = BEFORE - DAY * 7
    fake.add(WWW, {FIRST: DAYS[FIRST], older: DAYS[BEFORE], D2: DAYS[D2]})
    site = site_for(owner)  # noqa: F811
    use(owner, site, WWW)
    fetch(owner, site, 3)
    page = own_page(site, GUIDE)
    # The import that reached these stopped short, and the one after it went back a month only.
    Property.objects.update(unbroken_since=None)
    early = datetime.combine(older + DAY * 3, time(20), UTC)
    SearchPart.objects.filter(kind="total", day__lte=older).update(imported=early)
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
    assert row["before"]["clicks"]
    # And no limit takes what isn't known for 0.
    few = json.dumps([{"on": "clicks", "operator": "at_most", "value": "0"}])
    said = owner.get(f"/api/sites/{site}/pages", {**then, "filters": few})
    assert said.status_code == 200, said.content
    assert said.json()["rows"] == []


@pytest.mark.django_db(transaction=True)
def test_nothing_is_said_to_have_changed_from_what_is_not_known(owner, site):  # noqa: F811
    own_page(site, GUIDE)
    asked = {"range": f"{D2}_{D2}", "compare": f"{BEFORE}_{BEFORE}"}
    assert get(owner, site, "/table", by="pages", show="growing", **asked)["total"] == 2
    SearchDay.objects.filter(day=BEFORE).delete()
    lose("web", BEFORE, "own-query")
    grew = json.dumps([{"on": "clicks_change", "operator": "at_least", "value": "1"}])
    for by in ("queries", "pages"):
        everything = get(owner, site, "/table", by=by, **asked)
        assert everything["total"] and not any(row["before"] for row in everything["rows"])
        # In the order of what is known instead.
        for down in (True, False):
            changed = query.Question(
                start=D2,
                end=D2,
                compare=(BEFORE, BEFORE),
                by=["query" if by == "queries" else "page"],
                sort="clicks_change",
                descending=down,
            )
            said = query.ask(Workspace.objects.get(), site, changed)
            clicks = [row["clicks"] for row in said["rows"]]
            assert clicks == sorted(clicks, reverse=True) and said["matched"]["previous"] is None
        for more in ({"show": "growing"}, {"show": "declining"}, {"filters": grew}):
            said = get(owner, site, "/table", by=by, **more, **asked)
            assert (said["total"], said["rows"]) == (0, []), (by, more)
            assert not any((said["bands"] or {}).values())
    for filters, total in ((grew, 0), ("", 1)):
        said = owner.get(f"/api/sites/{site}/pages", {**asked, "filters": filters})
        assert said.status_code == 200 and said.json()["total"] == total


@pytest.mark.django_db(transaction=True)
def test_one_property_without_figures_does_not_hide_those_of_another(owner, site):  # noqa: F811
    own_page(site, GUIDE)
    asked = {"range": f"{D2}_{D2}", "compare": f"{BEFORE}_{BEFORE}"}
    alone = get(owner, site, **asked)["chart"]
    own = {"workspace": Workspace.objects.get(), "site_id": site}
    SiteScope.objects.create(kind="include", host="shop.example.com", path="/", **own)
    # Just added, for another address of the site, and nothing imported yet.
    shop = Property.objects.get()
    shop.pk, shop.site_url, shop.imported_at = uuid4(), "https://shop.example.com/", None
    shop._state.adding = True
    shop.save()
    SiteProperty.objects.create(property=shop, **own)
    said = get(owner, site, **asked)
    assert said["search"]["missing"]["days"] == 2 and not said["chart"]["absent"]
    assert (said["chart"]["now"], said["chart"]["before"]) == (alone["now"], alone["before"])
    for by in ("queries", "pages"):
        said = get(owner, site, "/table", by=by, **asked)
        assert not said["absent"] and all(row["before"] for row in said["rows"])
    get(owner, site, "/query", text="gutter guard", **asked)
    [row] = owner.get(f"/api/sites/{site}/pages", asked).json()["rows"]
    assert row["now"]["clicks"] and row["before"]["clicks"] and row["queries"]
    # So are the days one has, in the line and the list of them.
    said = get(owner, site, **asked)["chart"]
    assert [p["now"]["clicks"] for p in said["points"]] == [said["now"]["clicks"]]
    assert get(owner, site, "/table", by="dates", **asked)["total"] == 1
    # And a page with an address in each.
    guide = PageUrl.objects.get(page_id=row["id"])
    key, host, path = page_key("https://shop.example.com/guide")
    also = PageUrl.objects.create(
        **{"workspace": guide.workspace, "page_id": row["id"]}, key=key, host=host, path=path
    )
    [both] = owner.get(f"/api/sites/{site}/pages", asked).json()["rows"]
    assert (both["now"], both["before"]) == (row["now"], row["before"])
    also.delete()
    # But a page only the new one could have is not known, and that is not 0.
    own_page(site, "https://shop.example.com/hats")
    few = json.dumps([{"on": "clicks", "operator": "at_most", "value": "0"}])
    assert owner.get(f"/api/sites/{site}/pages", {**asked, "filters": few}).json()["rows"] == []
    rows = {r["address"]: r for r in owner.get(f"/api/sites/{site}/pages", asked).json()["rows"]}
    hats = rows["https://shop.example.com/hats"]
    assert (hats["now"], hats["before"], hats["queries"]) == (None, None, None)
    # Once it has the day, and not the one compared with, its page hasn't risen from 0.
    www = Property.objects.exclude(id=shop.id).get()
    for model in (SearchDay, SearchPart):
        for held in model.objects.filter(property=www, day=D2):
            held.pk, held.property, held._state.adding = None, shop, True
            held.save()
    address = SearchAddress.objects.create(
        workspace=own["workspace"],
        property=shop,
        digest="hats",
        address=hats["address"],
        host="shop.example.com",
        path="/hats",
        key=page_key(hats["address"])[0],
    )
    day = {"workspace": own["workspace"], "property": shop, "address": address, "day": D2}
    PageDay.objects.create(**day, clicks=40, impressions=90, position=2)
    said = get(owner, site, "/table", by="pages", **asked)
    assert {r["name"]: bool(r["before"]) for r in said["rows"]}[hats["address"]] is False
    grew = [r["name"] for r in get(owner, site, "/table", by="pages", show="growing", **asked)["rows"]]
    assert GUIDE in grew and hats["address"] not in grew
    [row] = [r for r in owner.get(f"/api/sites/{site}/pages", asked).json()["rows"] if r["id"] == hats["id"]]
    assert row["now"]["clicks"] == 40 and row["before"] is None


@pytest.mark.django_db(transaction=True)
def test_dates_that_are_not_known_are_not_a_fall(owner, site):  # noqa: F811
    own_page(site, GUIDE)
    workspace = Workspace.objects.get()
    # Before a day of it came in, and then with only quiet days beside the one that didn't.
    after = query.Question(start=D2 + DAY, end=D2 + DAY, compare="previous", by=["page"])
    lost = query.Question(start=D2 - DAY * 5, end=D2, compare=(BEFORE - DAY * 5, BEFORE), by=["page"])
    said = [query.ask(workspace, site, after)]
    SearchDay.objects.filter(day=D2).delete()
    said.append(query.ask(workspace, site, lost))
    for one in said:
        assert (one["matched"], one["rows"], one["total_rows"]) == (None, [], 0)
        assert "unknown, not 0" in one["notes"][0]


@pytest.mark.django_db(transaction=True)
def test_days_google_has_not_finished_are_neither_0_nor_all_there_is(owner, site):  # noqa: F811
    # Web has more days than another kind of search, whose newest nobody can say anything of yet.
    late, settled, old = google_today() - DAY, google_today() - DAY * figures.SETTLED, D2 - DAY * 5
    for model, of in ((SearchDay, {}), (SearchPart, {"source": "web"})):
        for held in model.objects.filter(day=D2, **of):
            held.pk, held.day, held._state.adding = None, late, True
            held.save()
    for model in (SearchPart, SourcePageDay, PropertyTotal):
        model.objects.filter(source="image").update(day=old)
    asked = {"compare": "none", "type": "image"}
    points = get(owner, site, range=f"{old}_{late}", **asked)["chart"]["points"]
    said = {p["start"]: p["now"] and p["now"]["impressions"] for p in points}
    assert said.pop(str(old))
    assert {day: n for day, n in said.items() if n is not None} == dict.fromkeys(
        (day for day in said if day <= str(settled)), 0
    )
    assert said[str(late)] is None
    rows = get(owner, site, "/table", by="dates", range=f"{old}_{late}", **asked)["rows"]
    assert str(late) not in {row["name"] for row in rows}
    # The quiet days before those were asked about, so that there was nothing is known.
    chart = get(owner, site, range=f"{old + DAY}_{late}", **asked)["chart"]
    assert (chart["absent"], chart["now"]["impressions"], chart["points"][-1]["now"]) == (False, 0, None)
    assert get(owner, site, range=f"{late}_{late}", **asked)["chart"]["absent"]


def copied(rows, **new) -> None:
    for held in list(rows):
        held.pk, held._state.adding = None, True
        for name, value in new.items():
            setattr(held, name, value)
        held.save()


def beside(site_id, site_url, **new) -> Property:
    """Another property of the same site."""
    own = {"workspace": Workspace.objects.get(), "site_id": site_id}
    prop = Property.objects.get()
    prop.pk, prop.site_url, prop._state.adding = uuid4(), site_url, True
    for name, value in new.items():
        setattr(prop, name, value)
    prop.save()
    SiteProperty.objects.create(property=prop, **own)
    return prop


def days_for(prop, *days) -> None:
    """Google has figures for the property on these, as far as anyone has looked."""
    www = Property.objects.exclude(id=prop.id).get()
    for day in days:
        copied(SearchDay.objects.filter(property=www, day=D2), property=prop, day=day)
        copied(SearchPart.objects.filter(property=www, day=D2, source="web"), property=prop, day=day)


@pytest.mark.django_db(transaction=True)
def test_a_property_with_nothing_of_a_page_takes_no_comparison_from_it(owner, site):  # noqa: F811
    own_page(site, GUIDE)
    asked = {"range": f"{D2}_{D2}", "compare": f"{BEFORE}_{BEFORE}"}
    [was] = owner.get(f"/api/sites/{site}/pages", asked).json()["rows"]
    # Its `http` twin came in for the newer day only, and has nothing of the page.
    days_for(beside(site, "http://www.example.com/", imported_at=None), D2)
    [row] = owner.get(f"/api/sites/{site}/pages", asked).json()["rows"]
    assert was["before"]["clicks"] and (row["now"], row["before"]) == (was["now"], was["before"])


@pytest.mark.django_db(transaction=True)
def test_a_twin_does_not_say_a_page_had_nothing(owner, site):  # noqa: F811
    page = own_page(site, GUIDE)
    twin = beside(site, "http://www.example.com/", imported_at=None)
    days_for(twin, D2)
    Property.objects.exclude(id=twin.id).update(imported_at=None)
    for model in (SearchDay, SearchPart, PageDay):
        model.objects.exclude(property=twin).filter(day=D2).delete()
    asked = {"range": f"{D2}_{D2}", "compare": f"{BEFORE}_{BEFORE}"}
    [row] = owner.get(f"/api/sites/{site}/pages", asked).json()["rows"]
    assert (row["now"], row["before"]) == (None, None)
    [point] = owner.get(f"/api/sites/{site}/pages/{page.id}", asked).json()["points"]
    assert point["now"] is None and point["before"]["clicks"]


@pytest.mark.django_db(transaction=True)
def test_a_page_s_line_has_a_gap_where_only_another_property_has_the_day(owner, site):  # noqa: F811
    own = {"workspace": Workspace.objects.get()}
    SiteScope.objects.create(kind="include", host="shop.example.com", path="/", site_id=site, **own)
    shop = beside(site, "https://shop.example.com/", imported_at=None)
    days_for(shop, D2 - DAY)
    page = own_page(site, "https://shop.example.com/hats")
    key, host, path = page_key("https://shop.example.com/hats")
    address = SearchAddress.objects.create(
        property=shop,
        digest="hats",
        address="https://shop.example.com/hats",
        key=key,
        host=host,
        path=path,
        **own,
    )
    PageDay.objects.create(
        property=shop, address=address, day=D2 - DAY, clicks=40, impressions=90, position=2, **own
    )
    asked = {"range": f"{D2 - DAY}_{D2}", "compare": "none"}
    points = owner.get(f"/api/sites/{site}/pages/{page.id}", asked).json()["points"]
    assert [p["now"] and p["now"]["clicks"] for p in points] == [40, None]


@pytest.mark.django_db(transaction=True)
def test_a_property_a_day_behind_is_said_to_be(owner, site):  # noqa: F811
    own = {"workspace": Workspace.objects.get()}
    SiteScope.objects.create(kind="include", host="shop.example.com", path="/", site_id=site, **own)
    late, prev = google_today() - DAY * 2, google_today() - DAY * 3
    shop = beside(site, "https://shop.example.com/")
    days_for(shop, prev)
    www = Property.objects.exclude(id=shop.id).get()
    for day in (prev, late):
        copied(SearchDay.objects.filter(property=www, day=D2), day=day)
        copied(SearchPart.objects.filter(property=www, day=D2, source="web"), day=day)
    asked = {"range": f"{prev}_{late}", "compare": "none"}
    assert get(owner, site, **asked)["chart"]["points"][-1]["now"] is not None
    link = make(owner, site, shows=asked)
    said = screen(link, "chart")
    assert any(exports.day(late) in note and "too low" in note for note in said["notes"])


@pytest.mark.django_db(transaction=True)
def test_the_fewest_first_without_saying_of_what(owner, site):  # noqa: F811
    said = query.ask(Workspace.objects.get(), site, query.Question(by=["page"], descending=False))
    assert [r["clicks"] for r in said["rows"]] == sorted(r["clicks"] for r in said["rows"])
    assert len({r["clicks"] for r in said["rows"]}) > 1


def test_a_page_has_not_fallen_to_what_is_not_known(monkeypatch):
    lost = {"a": (60, 0), "b": (60, 0), "c": (60, 0)}
    monkeypatch.setattr(opportunities, "_lost", lambda *_a: lost)
    monkeypatch.setattr(opportunities, "clicked_at", lambda *_a: 0.1)
    none = {"clicks": 0, "impressions": 0, "position": None}
    rows = [
        sitepages.Row("a", "", "", found=None, before={"clicks": 60}),
        sitepages.Row("b", "", "", found=none, before=None),
        sitepages.Row("c", "", "", found=none, before={"clicks": 60}),
    ]
    opportunities.judge(None, None, rows, [(D2, D2), (BEFORE, BEFORE)], Limits())
    assert [row.why for row in rows] == [(), (), ("losing",)]


@pytest.mark.django_db(transaction=True)
def test_a_page_in_a_list_is_known_by_the_kind_of_search_listed(owner, site):  # noqa: F811
    own_page(site, GUIDE)
    asked = {"by": "pages", "type": "image", "range": f"{BEFORE}_{BEFORE}", "compare": "none"}
    SearchDay.objects.filter(day=BEFORE).delete()
    lose("web", BEFORE, "own-query")
    [row] = get(owner, site, "/table", **asked)["rows"]
    assert row["page"]["now"]["impressions"] == row["now"]["impressions"] == 7


@pytest.mark.django_db(transaction=True)
def test_the_overview_of_a_site_says_nothing_of_dates_it_has_nothing_for(owner, site):  # noqa: F811
    summary = f"/api/sites/{site}/summary"
    assert owner.get(summary).json()["before"]["clicks"] == 6
    SearchDay.objects.filter(day__lt=D2).delete()
    SearchPart.objects.filter(day__lt=D2).delete()
    Property.objects.update(unbroken_since=D2, looked_since=D2, since=D2)
    said = owner.get(summary).json()
    assert said["now"]["clicks"] == 13 and said["before"] is None


@pytest.mark.django_db(transaction=True)
def test_ideas_say_what_the_queries_lack_and_not_the_pages(owner, site):  # noqa: F811
    SearchDay.objects.filter(day=D2).delete()
    text = ",".join(lines(owner, site, "ideas.csv"))
    assert "is missing" not in text and exports.RARE_IDEAS in text
    lose("web", D2, "own-query")
    assert f"{tables.day(D2)} is missing" in ",".join(lines(owner, site, "ideas.csv"))
