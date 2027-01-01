"""Sites side by side in the public API (docs/decisions/0227)."""

from datetime import timedelta

import pytest

from accounts.models import Membership, Workspace
from portfolio import reading, totals
from portfolio.models import GroupedSite, SiteCount, SiteGroup, SiteMove
from publicapi.models import ApiToken
from sites.models import Site

from .test_all_sites import DAY, counted, google, row  # noqa: F401 - `google` is a fixture
from .test_needs_attention import BEFORE, LAST, made, month
from .test_search_console import D1, D2, D3, DOMAIN, WWW, fake, fetch, site_for, use  # noqa: F401
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def reader(client, workspace):
    """Reads as an agent does: with a token its owner made, and no session."""
    maker = Membership.objects.get(organisation=workspace.organisation, role="owner").user
    _token, secret = ApiToken.issue(workspace, "agent", maker)

    def run(at: str, status: int = 200, **asked):
        got = client.get(f"/api/v1/{at}", asked, headers={"Authorization": f"Bearer {secret}"})
        assert got.status_code == status, got.content
        return got.json()

    return run


@pytest.fixture
def read(client, owner):
    return reader(client, Workspace.objects.get())


def test_sites_are_compared_with_what_each_lacks_in_words(owner, read):
    big = made("big", month(BEFORE, 100), month(LAST, 60))
    new = made("new", (LAST - DAY * 9, LAST, 5))
    said = read("all-sites")
    sites = {s["id"]: s for s in said["sites"]}
    assert (said["start"], said["end"], said["total"]) == (str(LAST - DAY * 27), str(LAST), None)
    assert sites[big]["name"] == "big"
    assert sites[big]["figures"]["clicks"] == 28 * 60
    assert sites[big]["figures"]["change"]["clicks"] == -28 * 40
    assert sites[new]["figures"]["change"] is None
    assert sites[new]["why"] == "its figures start after these dates do"
    assert any("Don't add sites up" in note for note in said["notes"])
    assert read("all-sites", start=str(LAST), end=str(LAST))["compared_with"]["end"] == str(LAST - DAY)
    read("all-sites", 400, start=str(LAST))


def test_other_dates_than_those_asked_for_are_said_or_refused(owner, read):
    made("big", month(BEFORE, 100), month(LAST, 60))
    first = LAST - DAY * 55
    said = read("all-sites", start=str(first - DAY * 9), end=str(LAST))
    assert said["start"] == str(first)
    assert any(f"these are for {first} to {LAST}" in note for note in said["notes"])
    assert "compared with nothing" in " ".join(said["notes"])
    said = read("all-sites", compare="last_year")
    assert "compared with the days just before instead" in " ".join(said["notes"])
    read("all-sites", 400, start="2019-01-01", end="2019-01-31")
    read("all-sites/across", 400, start=str(LAST), end=str(first))
    said = read("all-sites/across", start=str(first), end=str(LAST))
    assert (said["compared_with"], said["changed"]) == (None, [])
    assert "no earlier figures to compare with" in " ".join(said["notes"])
    # Competing compares nothing, so nothing is said of a comparison.
    said = read("all-sites/across", what="competing", start=str(first), end=str(LAST))
    assert (said["compared_with"], [n for n in said["notes"] if "compared" in n]) == (None, [])
    # Dates can be missing only because a site is still being added up.
    late = made("late", month(LAST, 5))
    SiteCount.objects.filter(site=late).update(shape="old")
    refused = read("all-sites", 400, start="2019-01-01", end="2019-01-31")
    assert "Ask again soon" in str(refused)


def test_explicit_dates_can_reach_the_newest_site(owner, read):
    ready = made("ready", month(LAST, 10))
    earlier = LAST - DAY * 2
    for name in ("behind-one", "behind-two"):
        made(name, month(earlier, 5), last=earlier)

    assert read("all-sites")["end"] == str(earlier)
    dates = {"start": str(LAST), "end": str(LAST), "compare": "none"}
    said = read("all-sites", **dates)
    assert (said["start"], said["end"]) == (str(LAST), str(LAST))
    for site in said["sites"]:
        if site["id"] == ready:
            assert site["figures"]["clicks"] == 10
        else:
            assert site["figures"] is None
    across = read("all-sites/across", what="competing", **dates)
    assert (across["end"], [site["id"] for site in across["counted"]]) == (str(LAST), [ready])


def test_public_comparisons_do_not_build_chart_points(owner, read, monkeypatch):
    site = made("ready", month(BEFORE, 10), month(LAST, 5))
    workspace = Workspace.objects.get()
    group = SiteGroup.objects.create(workspace=workspace, name="Group", shared=True)
    GroupedSite.objects.create(workspace=workspace, group=group, site_id=site)

    def no_chart(*args, **kwargs):
        pytest.fail("Public comparison should not build chart points")

    monkeypatch.setattr(reading, "_draw", no_chart)
    monkeypatch.setattr(totals, "_points", no_chart)
    compared = read("all-sites", group=str(group.id))
    assert compared["total"]["figures"]["clicks"] == 28 * 5
    across = read("all-sites/across", group=str(group.id), what="competing")
    assert [item["id"] for item in across["counted"]] == [site]


def test_a_group_has_a_total_that_names_who_is_left_out(owner, read):
    big, new = made("big", month(BEFORE, 100), month(LAST, 60)), made("new", (LAST - DAY * 9, LAST, 5))
    workspace = Workspace.objects.get()
    group = SiteGroup.objects.create(workspace=workspace, name="Both", shared=True)
    for site in (big, new):
        GroupedSite.objects.create(workspace=workspace, group=group, site_id=site)
    [listed] = read("site-groups")
    assert (listed["name"], sorted(s["name"] for s in listed["sites"])) == ("Both", ["big", "new"])
    total = read("all-sites", group=str(group.id))["total"]
    assert total["figures"]["clicks"] == 28 * 60
    assert [s["name"] for s in total["counted"]] == ["big"]
    assert [(s["name"], s["said"]) for s in total["left_out"]] == [
        ("new", "its figures start after these dates do")
    ]
    read("all-sites", 404, group=big)


def test_someone_elses_private_group_is_not_there(place, client):  # noqa: F811
    read = reader(client, place["a"])
    group = SiteGroup.objects.create(workspace=place["a"], name="Mel's", owner=place["people"]["member"])
    assert read("site-groups") == []
    read("all-sites", 404, group=str(group.id))
    read("all-sites/attention", 404, group=str(group.id))
    read("all-sites/across", 404, group=str(group.id))


def test_what_needs_attention_comes_with_names(owner, read):
    made("big", month(BEFORE, 100), month(LAST, 60))
    [fall] = read("all-sites/attention")["falls"]
    assert (fall["name"], fall["clicks_lost"], fall["beyond_the_season"]) == ("big", 1120, 1120)
    assert (fall["cause"], fall["lost_last_year_percent"]) == ("shown", None)


def test_what_changed_across_sites_has_each_sites_part(owner, google, read):  # noqa: F811
    google.add(WWW, {D2: [row(f"{WWW}a", 9, 90, 2.0)], D3: [row(f"{WWW}a", 4, 40, 2.0)]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    counted(owner)
    said = read("all-sites/across", what="pages", start=str(D3), end=str(D3))
    [page] = said["changed"]
    assert (page["name"], page["clicks"], page["previous"], page["change"]) == (f"{WWW}a", 4, 9, -5)
    assert page["sites"][0]["figures"]["change"]["clicks"] == -5
    assert (said["competing"], [s["id"] for s in said["counted"]]) == ([], [site])
    assert read("all-sites/across", what="competing")["competing"] == []
    read("all-sites/across", 400, compare="none")


def test_a_move_is_read_with_where_its_pages_went(owner, read):
    old, new = made("old", month(BEFORE, 10), month(LAST, 1)), made("new", (BEFORE + DAY, LAST, 8))
    move = SiteMove.objects.create(
        workspace=Workspace.objects.get(), old_id=old, new_id=new, moved_on=BEFORE + timedelta(days=1)
    )
    [listed] = read("site-moves")
    assert (listed["old"]["name"], listed["new"]["name"]) == ("old", "new")
    said = read(f"site-moves/{move.id}")
    assert (said["clicks_before"], said["clicks_old"], said["clicks_new"]) == (280, 28, 224)
    assert (said["pages"], said["total_rows"]) == ([], 0)
    read(f"site-moves/{old}", 404)


def test_a_token_stops_when_its_maker_no_longer_sees_figures(owner, read):
    Site.objects.create(workspace=Workspace.objects.get(), name="A", home="https://a.example/")
    Membership.objects.update(role="member")
    for at in ("site-groups", "all-sites", "all-sites/attention", "all-sites/across", "site-moves"):
        read(at, 401)
