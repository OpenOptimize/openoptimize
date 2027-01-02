"""The Reports screen and Close to the top: docs/decisions/0150. Everything here is made up, and
nothing is searched for or paid for."""

import json
from uuid import uuid4

import pytest
from django.utils import timezone

from accounts.models import Workspace
from googledata import opportunities
from googledata.models import Kind, Property, SearchPart, Source
from reports import registry
from reports.models import SavedReport
from reports.registry import Answer, Ask, Card, Choice, Column, Number, Refused, Report, Row
from reports.rows import matching, ordered
from sites.limits import Limits
from sites.models import Site

from .helpers import send
from .test_opportunities import CARS, fill, set_limits
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import by_path, fixture_site  # noqa: F401 - a fixture
from .test_site_pages import make_site, site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

CLOSE = "close-to-the-top"
# Enough at position 3 to say that a tenth of people click there.
ENOUGH = (CARS, "third", 100, 1000, 3.0)
database = pytest.mark.django_db(transaction=True)


def get(client, site: dict, path: str = f"/{CLOSE}", status: int = 200, settings=None, **asked) -> dict:
    if settings is not None:
        asked["settings"] = json.dumps(settings)
    said = client.get(f"/api/sites/{site['id']}/reports{path}", asked)
    assert said.status_code == status, said.content
    return said.json()


def names(client, site: dict, **asked) -> list[str]:
    return [row["name"] for row in get(client, site, **asked)["rows"]]


def save(client, site: dict, status: int = 201, **body) -> dict:
    given = {"report": CLOSE, "name": "Mine", **body}
    said = send(client, "post", f"/api/sites/{site['id']}/saved-reports", given)
    assert said.status_code == status, said.content
    return said.json()


# --- settings, with no database -------------------------------------------------------------


def _nothing(ask: Ask) -> Answer:
    return Answer(Card(0, "rows", "None."), [Column("n", "N")], [], 0, "n", True, [])


MADE_UP = Report(
    "made-up",
    "Made up",
    "For tests",
    1,
    _nothing,
    settings=(
        Number("least", "Least", lambda limits: limits.close_impressions, 1, 500),
        Number("share", "Share", 1.5, 0, 100, whole=False),
        Choice("show", "Show", "all", (("all", "All"), ("some", "Some"))),
    ),
    check=lambda said: "Too many" if said["least"] > 400 and said["show"] == "all" else "",
)


def test_settings_left_out_are_the_sites_own_limits():
    limits = Limits(close_impressions=7)
    assert MADE_UP.read({}, limits) == {"least": 7, "share": 1.5, "show": "all"}
    assert MADE_UP.read({"least": 9, "show": "some"}, limits) == {"least": 9, "share": 1.5, "show": "some"}


@pytest.mark.parametrize(
    "given",
    [
        {"least": 0},
        {"least": 501},
        {"least": 1.5},
        {"least": "9"},
        {"least": True},
        {"share": float("nan")},
        {"show": "none"},
        {"other": 1},
        {"least": 401},
    ],
)
def test_settings_that_cant_be_used_are_refused(given):
    with pytest.raises(Refused):
        MADE_UP.read(given, Limits())


def test_a_saved_report_still_opens_after_its_settings_have_changed():
    kept = MADE_UP.kept({"least": 9000, "share": 3, "gone": 1}, Limits())
    assert kept == {"least": 100, "share": 3, "show": "all"}
    # Together they no longer pass, so all go back.
    assert MADE_UP.kept({"least": 450, "share": 3}, Limits())["share"] == 1.5


def test_two_reports_never_share_a_key():
    registry.add(registry.find(CLOSE))
    with pytest.raises(ValueError, match="two reports"):
        registry.add(Report(CLOSE, "Another", "", 1, _nothing))


def test_rows_with_nothing_to_sort_by_come_last_either_way():
    rows = [Row(n, "query", {"n": v, "seen": s}) for n, v, s in [("a", None, 9), ("b", 1, 1), ("c", 2, 1)]]
    rows.append(Row("d", "query", {"n": 1, "seen": 5}))
    assert [r.name for r in ordered(rows, "n", True, "seen")] == ["c", "d", "b", "a"]
    assert [r.name for r in ordered(rows, "n", False, "seen")] == ["d", "b", "c", "a"]
    assert [r.name for r in ordered(rows, "name", True)] == ["d", "c", "b", "a"]
    assert [r.name for r in matching(rows, " A ")] == ["a"]


# --- close to the top -----------------------------------------------------------------------


@database
@pytest.mark.parametrize(
    ("position", "impressions", "listed"),
    [(4.0, 100, True), (20.0, 100, True), (3.9, 100, False), (20.1, 100, False), (8.0, 99, False)],
)
def test_the_limits_are_those_of_opportunities(fixture_site, position, impressions, listed):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {NEWEST: [(FLIGHTS, "flights", 1, impressions, position)]})
    assert names(client, site) == (["flights"] if listed else [])
    assert opportunities.is_close(position, impressions, 4, 20, 100) is listed


@database
def test_the_sites_own_limits_are_the_usual_settings(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {NEWEST: [(FLIGHTS, "flights", 1, 30, 25.0)]})
    assert names(client, site) == []
    set_limits(client, site, close_to=30, close_impressions=30)
    said = get(client, site)
    assert [row["name"] for row in said["rows"]] == ["flights"]
    assert said["settings"] == {"first": 4, "last": 30, "impressions": 30, "goal": 3}


@database
def test_extra_clicks_come_from_the_sites_own_click_rate(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(
        site,
        {
            NEWEST: [
                ENOUGH,
                (FLIGHTS, "cheap flights", 10, 500, 8.0),
                (HOTELS, "hotels", 1, 200, 9.0),
                # It already gets more than a tenth, so there is nothing more to say it would.
                (HOTELS, "loved hotel", 60, 300, 5.0),
            ]
        },
    )
    said = get(client, site)
    assert [(r["name"], r["values"]["extra"]) for r in said["rows"]] == [
        ("cheap flights", 40),
        ("hotels", 19),
        ("loved hotel", 0),
    ]
    assert said["card"] == {
        "value": 59,
        "kind": "count",
        "label": "more clicks in 28 days",
        "sentence": "If all 3 searches reached position 3. An estimate.",
    }
    assert said["card"] == get(client, site, f"/{CLOSE}/card")
    assert said["rows"][0]["why"] == (
        "Position 8.0, with 500 impressions. At position 3, 500 × 10.0% is about 50 clicks. It gets 10 now."
    )
    assert any("10.0%" in line for line in said["how"])
    # The best page for each, so there is somewhere to go.
    assert said["rows"][0]["page"]["id"] == str(by_path("/au/flights").id)


@pytest.mark.parametrize("first", [1, 2, 3, 3.5, 20])
def test_the_usual_settings_can_always_be_used(first):
    report, limits = registry.find(CLOSE), Limits(close_from=first)
    assert report.read({}, limits) == report.usual(limits)


@database
def test_a_search_already_there_has_no_estimate(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    set_limits(client, site, close_from=1)
    fill(site, {NEWEST: [ENOUGH, (FLIGHTS, "cheap flights", 9, 100, 8.0)]})
    said = get(client, site)
    assert [(r["name"], r["values"]["extra"]) for r in said["rows"]] == [
        ("cheap flights", 1),
        ("third", None),
    ]
    assert "3 or higher already" in said["rows"][1]["why"]
    assert said["card"]["label"] == "more click in 28 days"
    assert said["card"]["sentence"] == "If the 1 search below it reached position 3. An estimate."
    alone = get(client, site, settings={"last": 3})
    assert (alone["card"]["value"], alone["card"]["sentence"]) == (
        1,
        "It is at position 3 or higher already.",
    )


@database
def test_sorted_by_an_estimate_there_no_longer_is(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {NEWEST: [(FLIGHTS, "one", 1, 100, 8.0), (FLIGHTS, "two", 1, 200, 8.0)]})
    said = get(client, site, sort="extra", direction="asc")
    assert (said["sort"], said["direction"]) == ("impressions", "desc")
    assert [r["name"] for r in said["rows"]] == ["two", "one"]


@database
def test_a_few_days_of_figures_arent_called_28(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    hold(site, SITE, {NEWEST: [ENOUGH, (FLIGHTS, "flights", 1, 200, 8.0)]})
    assert get(client, site)["card"]["label"] == "more clicks in 1 day"


@database
def test_a_small_site_gets_no_estimate_and_is_never_told_nought(fixture_site):  # noqa: F811
    """A few clicks a month, most of them for searches Google doesn't name."""
    client, site, _, _ = fixture_site
    days = {NEWEST - DAY * n: [(CARS, None, 3, 40, 9.0)] for n in range(28)}
    days[NEWEST] = [
        (FLIGHTS, "cheap flights", 1, 40, 8.0),
        (HOTELS, "hotels", 0, 12, 9.0),
        (CARS, None, 2, 40, 9.0),
    ]
    days[NEWEST - DAY] = [(HOTELS, "rare", 0, 9, 9.0), (CARS, None, 3, 40, 9.0)]
    hold(site, SITE, days)
    said = get(client, site)
    # None was shown as often as a large site asks for, so it says how to see those there are.
    assert (said["rows"], said["card"]["value"], said["card"]["label"]) == ([], 0, "searches")
    assert said["offer"]["label"] == "Show the 2 searches with at least 10 impressions"
    said = get(client, site, settings=said["offer"]["settings"])
    assert [row["name"] for row in said["rows"]] == ["cheap flights", "hotels"]
    assert [row["values"]["extra"] for row in said["rows"]] == [None, None]
    assert "extra" not in [c["key"] for c in said["columns"]]
    assert (said["card"]["value"], said["card"]["label"]) == (2, "searches")
    assert "too little data" in said["card"]["sentence"] and "too little data" in said["rows"][0]["why"]
    assert said["left_out"][0] == ("Google doesn't say what was searched for 83 of 84 clicks on these dates.")
    assert said["offer"] is None


@database
def test_searching_sorting_and_paging(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    many = [(FLIGHTS, f"flight {n:02}", 1, 100 + n, 8.0) for n in range(60)]
    fill(site, {NEWEST: [*many, (HOTELS, 'site:example.com "hotels"', 0, 900, 8.0)]})
    first, second = get(client, site), get(client, site, page=2)
    assert (first["total"], len(first["rows"]), len(second["rows"])) == (60, 50, 10)
    assert first["rows"][0]["name"] == "flight 59" and (first["sort"], first["direction"]) == (
        "impressions",
        "desc",
    )
    # The last page when the one asked for isn't there.
    assert get(client, site, page=9)["page"] == 2
    assert names(client, site, q="FLIGHT 07") == ["flight 07"]
    assert names(client, site, sort="name")[0] == "flight 00"
    get(client, site, sort="nonsense", status=400)


@database
def test_what_cant_be_asked(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {})
    for settings in ({"first": 9, "last": 5}, {"goal": 0}, {"nonsense": 1}):
        get(client, site, settings=settings, status=400)
    for said in ("nonsense", "[]", '{"goal": NaN}'):
        assert client.get(f"/api/sites/{site['id']}/reports/{CLOSE}", {"settings": said}).status_code == 400
    get(client, site, "/nonsense", status=404)
    get(client, {"id": uuid4()}, status=404)


@database
def test_a_site_without_figures(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    said = get(client, site)
    assert (said["search"]["state"], said["card"], said["rows"]) == ("connect", None, [])
    get(client, site, f"/{CLOSE}/card", status=400)
    assert get(client, site, "")["reports"][0]["key"] == CLOSE


@database
def test_another_app_can_add_one_without_search_figures(fixture_site, monkeypatch):  # noqa: F811
    client, site, _, _ = fixture_site

    def work(ask: Ask) -> Answer:
        assert ask.periods == []
        rows = [Row(FLIGHTS, "page", {"links": 2}, FLIGHTS)]
        return Answer(
            Card(1, "page", "Has few links."), [Column("links", "Links")], rows, 1, "links", True, []
        )

    one = Report("few-links", "Few links", "", 5, work, action="see_all", needs_search=False)
    monkeypatch.setitem(registry._reports, one.key, one)
    assert [r["key"] for r in get(client, site, "")["reports"]][:2] == ["few-links", CLOSE]
    assert get(client, site, "/few-links")["card"]["value"] == 1
    assert get(client, site, "/few-links/card")["sentence"] == "Has few links."


# --- saved reports --------------------------------------------------------------------------


@database
def test_saving_changing_and_deleting(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    one = save(client, site, name="  Page  two ", settings={"first": 11}, range="91")
    # All of them, so that it says the same if the usual ones change.
    assert one["settings"] == {"first": 11, "last": 20, "impressions": 100, "goal": 3}
    assert (one["name"], one["range"]) == ("Page two", "91")
    set_limits(client, site, close_to=30)
    assert get(client, site, "")["saved"] == [one]
    save(client, site, name="Page two", status=409)
    save(client, site, name=" \0", status=400)
    save(client, site, settings={"first": 200}, status=400)
    save(client, site, report="nonsense", status=404)
    path = f"/api/sites/{site['id']}/saved-reports/{one['id']}"
    body = {"name": "Renamed", "settings": {"goal": 2}}
    changed = send(client, "put", path, body).json()
    assert (changed["name"], changed["settings"]["goal"], changed["range"]) == ("Renamed", 2, "28")
    assert send(client, "delete", path).status_code == 204
    assert (
        send(client, "delete", path).status_code == 404 and send(client, "put", path, body).status_code == 404
    )
    assert not SavedReport._base_manager.exists()


@database
def test_a_site_with_a_saved_report_can_be_deleted(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    save(client, site)
    assert send(client, "delete", f"/api/sites/{site['id']}").status_code == 204
    assert not SavedReport._base_manager.exists()


@database
@pytest.mark.parametrize(("name", "status"), [("ada", 200), ("mel", 403), ("vic", 403), ("gus", 403)])
def test_only_owners_and_admins_see_search_reports(place, name, status):  # noqa: F811
    owner = place["owner"]
    site = make_site(owner)
    own = save(owner, site)
    client = _login(f"{name}@example.com")
    assert client.get(f"/api/sites/{site['id']}/reports/{CLOSE}").status_code == status
    made = send(client, "post", f"/api/sites/{site['id']}/saved-reports", {"report": CLOSE, "name": "Theirs"})
    assert made.status_code == (201 if status == 200 else 403)
    path = f"/api/sites/{site['id']}/saved-reports/{own['id']}"
    assert send(client, "delete", path).status_code == (204 if status == 200 else 403)
    if name in ("mel", "vic"):
        said = get(client, site, "")
        assert (said["reports"], said["saved"], said["search"]) == ([], [], None)


@database
def test_another_workspaces_saved_report_is_never_reached(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    one = save(client, site)
    organisation = Site.objects.get(id=site["id"]).workspace.organisation
    other = Workspace.objects.create(organisation=organisation, name="Other")
    SavedReport._base_manager.filter(id=one["id"]).update(workspace=other)
    assert get(client, site, "")["saved"] == []
    assert send(client, "delete", f"/api/sites/{site['id']}/saved-reports/{one['id']}").status_code == 404


@database
def test_a_listing_of_none_still_gives_the_headline(fixture_site):  # noqa: F811
    client, site, _, _ = fixture_site
    fill(site, {NEWEST: [(FLIGHTS, "flights", 1, 100, 8.0)]})
    assert get(client, site, f"/{CLOSE}/card")["value"] == 1


@database
@pytest.mark.parametrize("address", [SITE, SITE.replace("https", "http")])
def test_nothing_read_yet_isnt_nothing_found(fixture_site, address):  # noqa: F811
    """An import lists its days first, and then takes a while to read what was searched on them."""
    client, site, _, _ = fixture_site
    page = FLIGHTS.replace(SITE, address)
    prop = hold(site, address, {NEWEST: [(page, "flights", 5, 500, 8.0)]})
    own = {"workspace_id": prop.workspace_id, "property": prop, "source": Source.WEB, "kind": Kind.TOTAL}
    days = [NEWEST - DAY * n for n in range(40)]
    SearchPart.objects.bulk_create([SearchPart(**own, day=day, imported=timezone.now()) for day in days])
    Property._base_manager.update(status="importing")
    said = get(client, site)
    assert (said["card"]["value"], said["card"]["sentence"]) == (
        None,
        "Search Console data is still importing.",
    )
    assert get(client, site, f"/{CLOSE}/card") == said["card"]
    # What has come in is still listed.
    assert [r["name"] for r in said["rows"]] == ["flights"]
    # Once it is over, what is missing is only missing.
    Property._base_manager.update(status="done")
    assert get(client, site, f"/{CLOSE}/card")["value"] is not None
