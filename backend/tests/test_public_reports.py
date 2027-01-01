"""The search reports through the public API: docs/decisions/0158. Everything is made up."""

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import Membership
from googledata.models import Property, SearchDay
from publicapi.models import ApiToken
from reports import registry
from sites.models import Site

from .test_opportunities import CARS
from .test_publicapi import bearer, make_workspace
from .test_reports import database, get
from .test_reports_ctr_and_falls import lose
from .test_search_console_pages import FLIGHTS, NEWEST, SITE, hold
from .test_site_index import fixture_site  # noqa: F401 - a fixture
from .test_site_pages import site_web  # noqa: F401 - a fixture
from .test_site_pages_screen import DAY, HOTELS
from .test_url_import import web  # noqa: F401 - a fixture
from .test_workspace_access import place  # noqa: F401 - a fixture

CUT_SHORT = "Google left some pages out, so figures can be too low."


def token_for(site: dict) -> dict:
    workspace = Site._base_manager.get(id=site["id"]).workspace
    maker = Membership.objects.filter(organisation=workspace.organisation).first().user
    _token, secret = ApiToken.issue(workspace, "agent", maker)
    return bearer(secret)


@pytest.fixture
def run(fixture_site, client):  # noqa: F811
    _, site, _, _ = fixture_site
    days = {
        NEWEST - DAY * n: [(FLIGHTS, "flights", 4, 60, 6.0), (CARS, "cars", 9, 40, 2.0)] for n in range(120)
    }
    for n in range(20):
        days[NEWEST - DAY * n].append((HOTELS, "rooms", 1, 30, 9.0))
    hold(site, SITE, days)
    head = token_for(site)

    def ask(key: str, status: int = 200, **asked) -> dict:
        at = f"/api/v1/sites/{site['id']}/reports/{key}"
        said = client.post(at, asked, content_type="application/json", headers=head)
        assert said.status_code == status, said.content
        return said.json()

    ask.site, ask.head, ask.client = site, head, client
    return ask


@database
def test_every_report_is_listed_and_can_be_run(run):
    listed = run.client.get(f"/api/v1/sites/{run.site['id']}/reports", headers=run.head).json()
    assert [r["key"] for r in listed] == [r.key for r in registry.all_()]
    step = next(
        s for r in listed if r["key"] == "searches-by-position" for s in r["settings"] if s["name"] == "step"
    )
    assert step["options"][0] == {"value": step["default"], "label": "28 days"}
    for report in listed:
        said = run(report["key"], chart=True)
        assert said["headline"]["sentence"] and said["how"], report["key"]
        assert (said["start"] is not None) == report["dates"] == (not said["over"])
        assert (said["chart"] is not None) == report["chart"]


@database
def test_it_agrees_with_the_screen(run, fixture_site):  # noqa: F811
    signed_in = fixture_site[0]
    said = run("close-to-the-top", settings={"impressions": 10}, sort="impressions", descending=True)
    screen = get(signed_in, run.site, settings={"impressions": 10}, sort="impressions", direction="desc")
    assert [(r["name"], r["values"], r["why"]) for r in said["rows"]] == [
        (r["name"], r["values"], r["why"]) for r in screen["rows"]
    ]
    assert said["rows"] and said["rows"][0]["page"] == FLIGHTS
    assert said["headline"]["value"] == screen["card"]["value"] and said["settings"] == screen["settings"]
    assert screen["search"]["partial"]
    assert said["notes"] == [*screen["left_out"], CUT_SHORT]


@database
def test_dates_are_chosen_and_never_swapped_for_others(run):
    start, end = NEWEST - timedelta(days=59), NEWEST - timedelta(days=30)
    said = run("new-and-lost-pages", start=str(start), end=str(end))
    assert (said["start"], said["end"]) == (str(start), str(end))
    assert said["compared_with"] == {"start": str(start - DAY * 30), "end": str(start - DAY)}
    assert run("new-and-lost-pages")["rows"][0]["name"] == HOTELS and said["rows"] == []
    assert run("rank-tracking", end=str(end))["start"] == str(end - DAY * 27)
    far = run("rank-tracking", 400, start="2020-01-01", end="2020-01-31")["detail"]
    assert "There are figures from" in far
    # Those partly outside are refused too, and the usual 28 days stop at the first day there is.
    for asked in (
        {"start": "2020-01-01"},
        {"end": "2020-01-31"},
        {"start": str(NEWEST + DAY)},
        {"start": str(start), "end": str(NEWEST + DAY)},
    ):
        assert "There are figures from" in run("rank-tracking", 400, **asked)["detail"]
    oldest = NEWEST - DAY * 119
    assert run("rank-tracking", end=str(oldest + DAY * 4))["start"] == str(oldest)
    assert "before the last" in run("rank-tracking", 400, start=str(end), end=str(start))["detail"]
    assert "takes no dates" in run("pages-by-month", 400, end=str(end))["detail"]


@database
def test_missing_days_are_said(run):
    lose(run.site, {NEWEST - DAY * 3, NEWEST - DAY * 5})
    notes = run("close-to-the-top")["notes"]
    assert any(f"between {NEWEST - DAY * 5} and {NEWEST - DAY * 3}" in note for note in notes)
    # One that takes no dates says so as well.
    said = run("searches-by-position")["notes"]
    assert any(note.startswith("2 days of the last 28 days haven't come in") for note in said)


@database
def test_what_is_wrong_with_the_figures_is_said(run):
    prop = Property._base_manager.get()
    assert not any("problem" in note or "import" in note for note in run("rank-tracking")["notes"])
    # With a day missing as well, both are said.
    SearchDay._base_manager.update(by_page=True)
    lose({"id": Site._base_manager.get().id}, {NEWEST - DAY * 4})
    assert CUT_SHORT not in run("rank-tracking")["notes"]
    SearchDay._base_manager.filter(day=NEWEST - DAY).update(capped=True)
    notes = run("rank-tracking")["notes"]
    assert CUT_SHORT in notes and any("hasn't come in" in note for note in notes)
    Property._base_manager.filter(id=prop.id).update(
        status="failed", error="Google said no", first_asked_at=timezone.now()
    )
    assert any("Google said no" in note for note in run("rank-tracking")["notes"])


@database
def test_what_it_cannot_answer_is_refused(run):
    assert run("no-such-report", 404)["detail"] == "There is no such report."
    assert "no setting called color" in run("low-ctr", 400, settings={"color": 1})["detail"]
    assert "has to be from" in run("low-ctr", 400, settings={"share": 1000})["detail"]
    assert "can't be sorted" in run("low-ctr", 400, sort="nothing")["detail"]
    # `true` isn't 1, as in the app.
    run("low-ctr", 422, settings={"last": True})
    run("low-ctr", 422, limit=True)
    run("low-ctr", 422, offset=True)
    # One that was only misspelled would otherwise answer another question.
    run("low-ctr", 422, setting={})
    page = run("pages-by-month", limit=1, offset=1)
    assert (page["total_rows"], len(page["rows"])) == (3, 1)


@database
def test_a_token_reads_its_own_sites_only(run, client):
    workspace, user = make_workspace("other@example.com")
    _token, secret = ApiToken.issue(workspace, "agent", user)
    head = bearer(secret)
    base = f"/api/v1/sites/{run.site['id']}/reports"
    assert client.get(base, headers=head).status_code == 404
    assert (
        client.post(f"{base}/low-ctr", {}, content_type="application/json", headers=head).status_code == 404
    )
    assert client.get(base).status_code == 401
    # Figures are for owners and admins, as in the app.
    Membership.objects.exclude(user=user).update(role="member")
    assert client.get(base, headers=run.head).status_code == 401


@database
def test_a_site_without_figures_says_so(fixture_site, client):  # noqa: F811
    _, site, _, _ = fixture_site
    said = client.post(
        f"/api/v1/sites/{site['id']}/reports/low-ctr",
        {},
        content_type="application/json",
        headers=token_for(site),
    )
    assert said.status_code == 400 and "no Search Console figures" in said.json()["detail"]
