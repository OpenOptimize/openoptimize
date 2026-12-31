"""Groups of sites and their totals: docs/decisions/0221. Every address and number is made up."""

from datetime import timedelta

import pytest

from portfolio.models import CountedDay, GroupedSite, SiteCount, SiteGroup

from .helpers import send
from .test_all_sites import DAY, DOMAIN, OTHER, counted, get, google, row  # noqa: F401 - `google` is a fixture
from .test_search_console import D3, WWW, fake, fetch, site_for, use  # noqa: F401 - `fake` is a fixture
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def group(client, *sites: str, name: str = "Client", shared: bool = False, status: int = 201) -> dict:
    said = send(client, "post", "/api/site-groups", {"name": name, "shared": shared, "sites": list(sites)})
    assert said.status_code == status, said.content
    return said.json()


def test_a_total_adds_sites_up_and_never_counts_a_page_twice(owner, google):  # noqa: F811
    days = {D3 - DAY * n: [row(f"{WWW}a", 3, 30, 2.0), row(f"{WWW}au/b", 2, 10, 6.0)] for n in range(4)}
    google.add(DOMAIN, days)
    google.add(OTHER, {D3 - DAY * n: [row(f"{OTHER}a", 5, 60, 4.0)] for n in range(4)})
    whole, folder = site_for(owner), site_for(owner, f"{WWW}au/", name="Folder")
    other = site_for(owner, OTHER, name="Other")
    empty = site_for(owner, "https://empty.example/", name="Empty")
    for site, property_ in ((whole, DOMAIN), (folder, DOMAIN), (other, OTHER)):
        use(owner, site, property_)
        fetch(owner, site)
    made = group(owner, whole, folder, other, empty)
    said = counted(owner, group=made["id"], range=f"{D3 - DAY}_{D3}")
    total = said["total"]
    # Two days of 5 and 5, and the folder's 2 are in the 5 already.
    assert (total["now"]["clicks"], total["before"]["clicks"]) == (20, 20)
    assert (total["now"]["impressions"], total["now"]["ctr"]) == (200, 0.1)
    # Each site's average weighs as much as its impressions: 60 at 2, 20 at 6 and 120 at 4.
    assert total["now"]["position"] == 3.6
    assert set(total["counted"]) == {whole, other}
    left = {each["site_id"]: (each["why"], each["by"]) for each in total["left"]}
    assert left == {folder: ("inside", [whole]), empty: ("waiting", [])}
    # The chart is of the same sites, on the same dates.
    assert [p["now"]["clicks"] for p in total["points"]] == [10, 10]
    assert [p["before"]["clicks"] for p in total["points"]] == [10, 10]
    assert [(p["start"], p["before_start"]) for p in total["points"]] == [
        (str(D3 - DAY), str(D3 - DAY * 3)),
        (str(D3), str(D3 - DAY * 2)),
    ]
    # A folder whose site isn't in the group counts for itself.
    alone = group(owner, folder, other, name="Two")
    assert get(owner, group=alone["id"], range=f"{D3 - DAY}_{D3}")["total"]["now"]["clicks"] == 14


def test_a_site_without_every_day_is_left_out_of_a_comparison_and_kept_without_one(owner, google):  # noqa: F811
    google.add(WWW, {D3 - DAY * n: [row(f"{WWW}a", 3, 30, 2.0)] for n in range(4)})
    google.add(OTHER, {D3 - DAY * n: [row(f"{OTHER}a", 5, 60, 4.0)] for n in range(3)})
    one, two = site_for(owner), site_for(owner, OTHER, name="Other")
    use(owner, one, WWW)
    use(owner, two, OTHER)
    fetch(owner, one)
    fetch(owner, two)
    made = group(owner, one, two)
    asked = {"group": made["id"], "range": f"{D3 - DAY}_{D3}"}
    total = counted(owner, **asked)["total"]
    assert (total["now"]["clicks"], total["before"]["clicks"], total["partial"]) == (6, 6, False)
    assert total["left"] == [{"site_id": two, "why": "started", "by": []}]
    total = get(owner, **{**asked, "range": f"{D3 - DAY * 3}_{D3}", "compare": "none"})["total"]
    assert (total["now"]["clicks"], total["before"], total["partial"], total["left"]) == (27, None, True, [])
    assert [(p["now"]["clicks"], p["part"]) for p in total["points"]] == [
        (3, True),
        (8, False),
        (8, False),
        (8, False),
    ]


def test_weeks_with_days_missing_are_marked(owner, google):  # noqa: F811
    google.add(WWW, {D3: [row(f"{WWW}a", 1, 10, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    made = group(owner, site)
    counted(owner)
    # The days before it are written as they would be counted: importing 120 takes minutes.
    for same in list(CountedDay.objects.all()):
        for n in range(1, 120):
            same.pk, same.day, same._state.adding = None, D3 - DAY * n, True
            same.save()
    SiteCount.objects.update(first=D3 - DAY * 119)
    asked = {"group": made["id"], "range": f"{D3 - DAY * 119}_{D3}", "compare": "none"}
    lost = [D3 - DAY * n for n in range(8, 13)]
    CountedDay.objects.filter(day__in=lost).update(clicks=0, impressions=0, held=False, known=False)
    points = get(owner, **asked)["total"]["points"]
    # The first is one day, and one of the others has two of its seven.
    assert [(p["now"]["clicks"], p["part"]) for p in (points[0], points[-2], points[-1])] == [
        (1, True),
        (2, True),
        (7, False),
    ]
    assert [p["part"] for p in points].count(True) == 2
    # Dates nothing is known of are not zero.
    total = get(owner, **{**asked, "range": f"{lost[-1]}_{lost[0]}"})["total"]
    assert (total["now"], total["counted"]) == (None, [])
    assert total["left"] == [{"site_id": site, "why": "none", "by": []}]


def test_a_group_saved_from_a_list_that_is_out_of_date(owner, monkeypatch):
    kept, gone = site_for(owner), site_for(owner, OTHER, name="Other")
    made = group(owner, kept, gone)
    assert send(owner, "delete", f"/api/sites/{gone}").status_code == 204
    path = f"/api/site-groups/{made['id']}"
    body = {"name": "Renamed", "shared": False, "sites": [kept, gone]}
    said = send(owner, "put", path, body)
    assert (said.status_code, said.json()["name"], said.json()["sites"]) == (200, "Renamed", [kept])
    # Deleted by someone else right after it was saved.
    monkeypatch.setattr("portfolio.api._groups", lambda *_: [])
    assert send(owner, "put", path, body).status_code == 404


def test_a_groups_dates_are_its_own_sites(owner, google):  # noqa: F811
    google.add(WWW, {D3: [row(f"{WWW}a", 3, 30, 2.0)]})
    google.add(OTHER, {D3 - timedelta(days=2): [row(f"{OTHER}a", 5, 60, 4.0)]})
    one, two = site_for(owner), site_for(owner, OTHER, name="Other")
    use(owner, one, WWW)
    use(owner, two, OTHER)
    fetch(owner, one)
    fetch(owner, two)
    made = group(owner, two)
    said = counted(owner, group=made["id"], compare="none")
    assert ([s["id"] for s in said["sites"]], said["dates"]["last"]) == ([two], str(D3 - DAY * 2))
    assert get(owner)["total"] is None
    # An empty group is a group with nothing to add up.
    nobody = get(owner, group=group(owner, name="Empty")["id"])
    assert (nobody["sites"], nobody["dates"], nobody["total"]["now"]) == ([], None, None)


def test_who_sees_and_changes_a_group(place):  # noqa: F811
    owner, member, viewer = place["owner"], _login("mel@example.com"), _login("vic@example.com")
    site, other = site_for(owner), site_for(owner, OTHER, name="Other")

    def names(client) -> list[str]:
        return [g["name"] for g in get(client)["groups"]]

    mine = group(member, site, name="Mine")
    ours = group(member, site, name="Ours", shared=True)
    assert (mine["mine"], mine["can_change"], mine["sites"]) == (True, True, [site])
    # Private is private, to owners too.
    assert (names(member), names(owner), names(viewer)) == (["Mine", "Ours"], ["Ours"], ["Ours"])
    path = f"/api/site-groups/{mine['id']}"
    changed = {"name": " Both ", "shared": False, "sites": [other, site]}
    assert send(owner, "put", path, changed).status_code == 404
    assert send(owner, "delete", path).status_code == 404
    assert get(owner, 404, group=mine["id"])
    said = send(member, "put", path, changed).json()
    assert (said["name"], set(said["sites"])) == ("Both", {site, other})
    # A shared one is changed by its owner and by admins, and only its owner can make it private.
    path = f"/api/site-groups/{ours['id']}"
    changed = {"name": "All of ours", "shared": True, "sites": [other]}
    assert send(viewer, "put", path, changed).status_code == 403
    assert send(viewer, "delete", path).status_code == 403
    assert send(owner, "put", path, changed).json()["sites"] == [other]
    assert send(owner, "put", path, {**changed, "shared": False}).status_code == 403
    # A viewer keeps groups of their own and shares none.
    group(viewer, site, name="Viewer's")
    group(viewer, site, name="For all", shared=True, status=403)
    group(owner, name="  ", status=422)
    # Figures stay with owners and admins.
    said = get(member, group=ours["id"])
    assert (said["total"], said["sites"]) == (None, [])
    assert send(owner, "delete", f"/api/sites/{other}").status_code == 204
    assert not GroupedSite.objects.filter(site=other).exists()
    assert send(owner, "delete", path).status_code == 204
    assert not SiteGroup.objects.filter(id=ours["id"]).exists()
