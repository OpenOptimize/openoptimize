"""The public API's read of Google Analytics figures (docs/decisions/0148). Every number is made up."""

from __future__ import annotations

import pytest

from accounts.models import Membership
from analytics.models import AnalyticsPart, AnalyticsProperty, Kind, SiteAnalytics
from analytics.titles import TITLES
from publicapi.models import ApiToken
from sites.models import Site

from .test_analytics_not_found import a_page
from .test_analytics_screen import HOST, Held, ago, site  # noqa: F401

pytestmark = [pytest.mark.django_db, pytest.mark.no_lock_order_check]


@pytest.fixture
def ask(client, owner, site):  # noqa: F811
    workspace = Site.objects.get(id=site).workspace
    _token, secret = ApiToken.issue(workspace, "agent", Membership.objects.get().user)

    def asked(tail: str = "", status: int = 200, at: str = site, **given) -> dict:
        path = f"/api/v1/sites/{at}/analytics{tail}"
        said = client.get(path, given, headers={"Authorization": f"Bearer {secret}"})
        assert said.status_code == status, said.content
        return said.json()

    return asked


def names(said: dict) -> dict[str, int]:
    return {row["name"]: row["now"]["sessions"] for row in said["rows"]}


def test_visits_by_day_then_by_channel_and_for_one_page(ask, site):  # noqa: F811
    held = Held(site)
    held.visit(4, sessions=5, engaged=4)
    held.visit(4, "/other", channel="Direct", source=("(direct)", "(none)"), sessions=2)
    said = ask()
    assert (said["start"], said["end"]) == (str(ago(30)), str(ago(3)))
    assert said["total"]["sessions"] == 7 and said["total_before"] is None and said["total_rows"] == 28
    assert names(said)[str(ago(4))] == 7 and names(said)[str(ago(5))] == 0
    assert names(ask(what="channels")) == {"Organic Search": 5, "Direct": 2}
    one = ask(what="sources", page=f"https://{HOST}/other")
    assert names(one) == {"(direct) / (none)": 2} and one["total"]["sessions"] == 2
    only = ask(what="pages", only="channel", value="Direct")
    assert names(only) == {f"{HOST}/other": 2}


def test_days_not_held_are_said_and_not_compared(ask, site):  # noqa: F811
    held = Held(site)
    held.visit(4, sessions=5)
    held.visit(12, sessions=3)
    said = ask(start=str(ago(10)), end=str(ago(4)), compare="previous", what="channels")
    assert said["compared_with"] == {"start": str(ago(17)), "end": str(ago(11))}
    assert said["rows"][0]["before"]["sessions"] == 3 and said["total_before"]["sessions"] == 3
    said = ask(compare="last_year")
    assert said["compared_with"] is None and said["notes"][0].startswith("Not compared")
    AnalyticsPart.objects.filter(day=ago(6)).delete()
    assert any("1 day of these dates have no figures" in note for note in ask()["notes"])
    AnalyticsPart.objects.filter(kind=Kind.DEVICE).delete()
    said = ask(what="devices")
    assert said["rows"] == [] and any("doesn't mean 0" in note for note in said["notes"])


def test_ai_tools_say_they_are_a_floor(ask, site):  # noqa: F811
    held = Held(site)
    held.visit(4, source=("chatgpt.com", "referral"), sessions=4)
    held.visit(4, "/other", sessions=9)
    said = ask(what="ai")
    assert names(said) == {"ChatGPT": 4}
    assert any("real number is higher" in note for note in said["notes"])
    assert names(ask(what="pages", only="ai")) == {f"{HOST}/guide": 4}


@pytest.mark.parametrize(
    "given",
    [
        {"only": "channel"},
        {"value": "Direct"},
        {"what": "devices", "only": "channel", "value": "Direct"},
        {"start": "2026-02-02", "end": "2026-02-01"},
        {"page": "ftp://example.com/"},
        {"page": f"https://{HOST}/guide?id=1"},
    ],
)
def test_what_cannot_be_answered_is_refused(ask, site, given):  # noqa: F811
    Held(site)
    ask(status=400, **given)


def test_a_misspelled_question_is_refused(ask, site):  # noqa: F811
    Held(site)
    ask(status=422, chanel="Direct")


def test_nothing_chosen_or_not_an_admin(ask, site):  # noqa: F811
    assert "no Google Analytics property" in ask(status=404)["detail"]
    Held(site, days=[1])
    AnalyticsPart.objects.all().delete()
    assert "have been imported" in ask(status=404)["detail"]
    ask(status=404, at="0" * 32)
    Membership.objects.update(role="member")
    # A token does no more than its maker still can.
    ask(status=401)
    ask("/not-found", status=401)


def test_pages_not_found_come_with_the_closest(ask, site):  # noqa: F811
    from analytics.models import AnalyticsPlace, NotFoundDay

    held = Held(site)
    a_page(site, "/guides/kitchen-lights")
    place = AnalyticsPlace.objects.create(
        workspace=held.ws, property=held.p, digest="x", key=f"{HOST}/kitchen-lights", host=HOST,
        path="/kitchen-lights",
    )  # fmt: skip
    assert ask("/not-found")["rows"] == []
    assert any("doesn't mean there are none" in n for n in ask("/not-found")["notes"])
    AnalyticsProperty.objects.update(not_found_titles=list(TITLES))
    held.parts([Kind.NOT_FOUND], range(1, 61))
    NotFoundDay.objects.create(
        workspace=held.ws, property=held.p, place=place, day=ago(5), title="Page not found",
        came="chatgpt.com", views=3, people=2,
    )  # fmt: skip
    [row] = ask("/not-found")["rows"]
    assert row["address"] == f"https://{HOST}/kitchen-lights" and row["views"] == 3
    assert row["likely_made_up"] and row["ai_tools"] == [{"source": "ChatGPT", "views": 3}]
    assert row["closest_page"].endswith("/guides/kitchen-lights")


def test_a_property_taken_off_the_site_is_not_shown(ask, site):  # noqa: F811
    held = Held(site)
    held.visit(4, sessions=5)
    SiteAnalytics.objects.all().delete()
    ask(status=404)
