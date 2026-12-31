"""Searches and pages across several sites: docs/decisions/0225. All of it is made up."""

import pytest

from portfolio.models import CountedDay

from .helpers import send
from .test_all_sites import DAY, OTHER, counted, google  # noqa: F401 - `google` is a fixture
from .test_search_console import D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_site_groups import group
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

THIRD = "https://third.example/"
NOW, BEFORE = D3, D3 - DAY
DATES = {"range": f"{NOW}_{NOW}", "compare": f"{BEFORE}_{BEFORE}"}


def across(client, status: int = 200, **asked) -> dict:
    said = client.get("/api/all-sites/across", {**DATES, **asked})
    assert said.status_code == status, said.content
    return said.json()


def made(owner, google, home: str, name: str, now: list, before: list) -> str:  # noqa: F811
    """A site with these (path, search, country, clicks, impressions, position) on two days."""
    google.add(
        home,
        {day: [(home + path, *rest) for path, *rest in own] for day, own in ((NOW, now), (BEFORE, before))},
    )
    site = site_for(owner, home, name=name)
    use(owner, site, home)
    fetch(owner, site)
    return site


def test_searches_and_pages_are_added_up_over_all_the_sites(owner, google):  # noqa: F811
    one = made(
        owner,
        google,
        WWW,
        "One",
        [("a", "gutters", "aus", 4, 40, 2.0), ("b", "ladders", "aus", 9, 90, 2.0)],
        [
            ("a", "gutters", "aus", 10, 90, 2.0),
            ("b", "ladders", "aus", 5, 90, 2.0),
            ("b", "seen", "aus", 0, 9, 9.0),
        ],
    )
    two = made(
        owner,
        google,
        OTHER,
        "Two",
        [("a", "gutters", "aus", 3, 30, 4.0), ("c", "ladders", "aus", 1, 10, 4.0)],
        [("a", "gutters", "aus", 5, 50, 4.0), ("c", "ladders", "aus", 6, 60, 4.0)],
    )
    counted(owner)
    said = across(owner)
    # Ladders gained four in one and lost five in the other: one less in all.
    assert [(r["name"], r["before"], r["now"]) for r in said["moved"]] == [
        ("gutters", 15, 7),
        ("ladders", 11, 10),
    ]
    assert [(s["site_id"], s["before"]["clicks"], s["now"]["clicks"]) for s in said["moved"][0]["sites"]] == [
        (one, 10, 4),
        (two, 5, 3),
    ]
    # The site that fell comes first.
    assert [s["site_id"] for s in said["moved"][1]["sites"]] == [two, one]
    assert (said["total"], set(said["counted"]), said["left"], said["even"]) == (2, {one, two}, [], True)
    assert across(owner, way="rose")["moved"] == []
    pages = across(owner, what="pages")["moved"]
    assert [(r["name"], r["now"] - r["before"]) for r in pages] == [
        (f"{WWW}a", -6),
        (f"{OTHER}c", -5),
        (f"{OTHER}a", -2),
    ]
    assert [r["name"] for r in across(owner, what="pages", way="rose")["moved"]] == [f"{WWW}b"]
    assert [r["name"] for r in across(owner, q="LADD")["moved"]] == ["ladders"]
    # Only those of a group, and hidden ones count in it and nowhere else.
    alone = group(owner, one)["id"]
    send(owner, "put", f"/api/all-sites/{one}/choice", {"pinned": False, "hidden": True})
    assert [r["before"] for r in across(owner, group=alone)["moved"]] == [10]
    assert [g["name"] for g in across(owner)["groups"]] == ["Client"]
    assert across(owner)["counted"] == [two]
    # A day beside two says nothing of a rise or a fall.
    uneven = across(owner, range=f"{BEFORE}_{NOW}")
    assert (uneven["even"], uneven["moved"], uneven["total"]) == (False, [], 0)
    # Pages of a day still to come would all seem to have lost their clicks.
    CountedDay.objects.filter(site_id=two, property=None, day=NOW).update(known=False)
    said = across(owner)
    assert (said["counted"], [(x["site_id"], x["why"]) for x in said["left"]]) == ([], [(two, "gaps")])


def test_two_sites_compete_in_the_same_country_only(owner, google):  # noqa: F811
    one = made(
        owner,
        google,
        WWW,
        "One",
        [
            ("a", "gutters", "aus", 6, 80, 8.0),
            ("a", "nearly", "aus", 6, 60, 8.0),
            ("a", "best", "aus", 6, 100, 1.5),
            ("a", "abroad", "aus", 6, 200, 8.0),
            ("a", "small", "aus", 6, 300, 8.0),
            ("a", "site:example.com", "aus", 6, 300, 8.0),
        ],
        [],
    )
    two = made(
        owner,
        google,
        OTHER,
        "Two",
        [
            ("b", "gutters", "aus", 2, 20, 12.0),
            ("b", "nearly", "aus", 6, 39, 8.0),
            ("b", "best", "aus", 6, 100, 2.5),
            ("b", "abroad", "nzl", 6, 200, 8.0),
            ("b", "small", "aus", 6, 74, 8.0),
            ("b", "site:example.com", "aus", 6, 300, 8.0),
        ],
        [],
    )
    counted(owner)
    said = across(owner, what="competing", compare="none")
    assert [(r["name"], r["short"], r["clicks"], r["impressions"]) for r in said["shared"]] == [
        ("gutters", "AU", 8, 100)
    ]
    assert [(s["site_id"], s["now"]["position"]) for s in said["shared"][0]["sites"]] == [(one, 8), (two, 12)]
    assert (said["total"], said["top"], said["moved"]) == (1, 1, [])


def test_a_share_is_of_what_every_site_had_there(owner, google):  # noqa: F811
    few = {"wide": 19, "near": 0}
    homes = [WWW, OTHER, *(f"https://small-{n}.example/" for n in range(4))]
    shown = [{"wide": 80, "near": 45}, {"wide": 20, "near": 45}, {**few, "near": 15}, few, few, few]
    for home, own in zip(homes, shown, strict=True):
        made(owner, google, home, home, [("a", name, "aus", 1, n, 8.0) for name, n in own.items() if n], [])
    counted(owner)
    # The second has a ninth of the wide one. Two have most of the other, which makes 100 with the third.
    said = across(owner, what="competing", compare="none")["shared"]
    assert [(r["name"], r["clicks"], r["impressions"], len(r["sites"])) for r in said] == [
        ("near", 3, 105, 2)
    ]


def test_a_site_whose_figures_start_later_is_said_to_be_short(owner, google):  # noqa: F811
    google.add(WWW, {day: [(f"{WWW}a", "gutters", "aus", 1, 100, 8.0)] for day in (BEFORE, NOW)})
    google.add(OTHER, {NOW: [(f"{OTHER}a", "gutters", "aus", 1, 100, 8.0)]})
    for home in (WWW, OTHER):
        site = site_for(owner, home, name=home)
        use(owner, site, home)
        fetch(owner, site)
    counted(owner)
    asked = {"what": "competing", "compare": "none"}
    assert across(owner, **asked, range=f"{BEFORE}_{NOW}")["partial"] is True
    assert across(owner, **asked)["partial"] is False


def test_a_site_inside_another_does_not_compete_with_it(owner, google):  # noqa: F811
    rows = [("au/a", "gutters", "aus", 5, 200, 8.0)]
    whole = made(owner, google, WWW, "Whole", rows, rows)
    folder = site_for(owner, f"{WWW}au/", name="Folder")
    use(owner, folder, WWW)
    counted(owner)
    said = across(owner, what="competing")
    assert (said["shared"], said["counted"]) == ([], [whole])
    assert said["left"] == [{"site_id": folder, "why": "inside", "by": [whole]}]


def test_across_sites_is_for_owners_and_admins(place):  # noqa: F811
    assert across(place["owner"])["moved"] == []
    across(_login("mel@example.com"), status=403)
    across(_login("gus@example.com"), status=403)
    across(place["owner"], status=404, group="00000000-0000-0000-0000-000000000000")
