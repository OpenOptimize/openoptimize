# ruff: noqa: F811 - fixtures from other tests
"""Alerts in the public API (docs/decisions/0216)."""

import pytest
from django.utils import timezone

from accounts.models import User
from alerts.models import Alert, OwnAlert, SiteCheck
from alerts.registry import GOOD, LOOK, WATCH, CannotSay, Figure, Found, Item, Point, What, register, source
from publicapi.models import ApiToken
from sites.models import Site

from .test_alerts import DAY, Limits, go, made, mark, next_day, site  # noqa: F401
from .test_workspace_access import place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def head(workspace, maker=None) -> dict:
    _token, secret = ApiToken.issue(workspace, "agent", maker or User.objects.earliest("created"))
    return {"Authorization": f"Bearer {secret}"}


@pytest.fixture
def ask(client, site):
    said = head(site.workspace)

    def run(path: str = "", status: int = 200, **given):
        got = client.get(f"/api/v1/alerts{path}", given, headers=said)
        assert got.status_code == status, got.content
        return got.json()

    return run


def test_it_lists_the_open_ones_most_serious_first(made, site, ask):
    made.found = lambda look: [
        Found("Rising", GOOD, subject="a"),
        Found("Clicks fell", LOOK, subject="b", figures=[Figure("Clicks", 660, 1000)]),
        Found("Impressions fell", WATCH, subject="c", figures=[Figure("Impressions", None)]),
    ]
    go(site)
    said = ask()
    assert [a["title"] for a in said["alerts"]] == ["Clicks fell", "Impressions fell", "Rising"]
    assert said["total"] == said["counts"]["open"] == 3
    first, second, _ = said["alerts"]
    assert first["figures"] == [{"name": "Clicks", "now": 660, "before": 1000, "unit": "", "better": ""}]
    assert second["figures"][0]["now"] is None
    assert first["site_name"] == site.name and first["url"].endswith(f"/alerts?open={first['id']}")
    assert [a["title"] for a in ask(severity="good")["alerts"]] == ["Rising"]
    assert [a["title"] for a in ask(limit=1, offset=1)["alerts"]] == ["Impressions fell"]
    assert ask(offset=50)["alerts"] == [] and ask(offset=50)["total"] == 3
    assert "nothing.like-it" in ask("?check=nothing.like-it", 422)["detail"]
    ask("?check=%00", 422)
    # None of them says when it began, only when it was first found.
    assert first["began"] is None and first["since"] == first["day"]
    assert ask(site=str(site.id))["checked"] is not None and said["checked"] is None
    # A filter it doesn't know would otherwise be dropped, and answer another question.
    assert "state" in ask("?state=open", 422)["detail"]
    # The last of two would win, and nobody would hear of the first.
    assert "status" in ask("?status=open&status=resolved", 422)["detail"]


def test_a_snooze_that_has_ended_is_open(made, site, ask):
    next_day(made, site, "a")
    mark(site, "snoozed", timezone.now() + 3 * DAY)
    assert ask()["total"] == 0
    (row,) = ask("?status=snoozed")["alerts"]
    assert row["url"].endswith("&status=snoozed")
    Alert.objects.update(snoozed_until=timezone.now() - DAY)
    assert ask()["alerts"][0]["status"] == "open" and not ask("?status=snoozed")["alerts"]


def test_one_has_what_is_behind_it(made, site, ask):
    made.found = lambda look: [
        Found(
            "2 pages fell",
            LOOK,
            subject="a",
            items=[Item(What.PAGE, "https://example.com/a", [Figure("Clicks", 3, 90)])],
            series=[Point(look.day, None)],
            series_name="Clicks",
            notes=["Rare searches are left out."],
        )
    ]
    go(site)
    said = ask(f"/{Alert.objects.get().id}")
    assert said["items"] == [
        {
            "kind": "page",
            "name": "https://example.com/a",
            "figures": [{"name": "Clicks", "now": 3, "before": 90, "unit": "", "better": ""}],
        }
    ]
    assert said["series"]["points"][0]["value"] is None and "about" in said
    assert said["notes"] == ["Rare searches are left out."]


def test_an_empty_list_says_what_it_cannot_tell(made, site, ask):
    at = {"site": str(site.id)}
    assert ask(**at)["notes"][0] == "No check has looked at this site yet."

    def cannot(look):
        raise CannotSay("It needs two weeks of figures.")

    made.found = cannot
    go(site)
    said = ask(**at)["notes"]
    assert any(n.startswith("Can't answer yet: ") and "It needs two weeks" in n for n in said)
    assert not any("No check has looked" in n for n in said)
    # Asked about them all, those nothing has looked at are named too, and share a note.
    for n in range(12):
        home = f"https://{n}.example.com/"
        Site.objects.create(workspace=site.workspace, name=f"Site {n:02}", home=home)
    said = ask()["notes"]
    assert any(n.startswith(f"Can't answer yet for {site.name}: ") for n in said)
    (unseen,) = (n for n in said if n.startswith("No check has looked"))
    assert "Site 00, Site 01" in unseen and unseen.endswith("Site 09 and 2 more yet.")
    SiteCheck.objects.update(on=False)
    OwnAlert.objects.create(workspace=site.workspace, site=site, on=False, rule={})
    said = ask(**at)["notes"]
    (off,) = (n for n in said if n.startswith("Turned off, so nothing new is found: "))
    assert off.endswith("some of your own alerts.") and not any("two weeks" in n for n in said)


def test_a_check_that_has_not_looked_is_named_though_another_has(made, site, ask):
    at = {"site": str(site.id)}
    register("made.stopped", "Stopped", Limits, lambda look: [], source="made", every_look=True)
    # A failed import: only the check on imports looks, and there were figures before there were alerts.
    go(site, brought=False)
    said = ask(**at)
    assert said["notes"] == ["Hasn't looked yet: Clicks fell."] and said["checked"] is None
    go(site)
    said = ask(**at)
    assert said["notes"] == [] and said["checked"] == str(made.day)
    # Its limits changed, and nothing has run since.
    SiteCheck.objects.filter(check_name="made.fell").update(day=None, unsure="")
    assert ask(**at)["notes"] == ["Hasn't looked yet: Clicks fell."]


def test_during_a_first_import_the_check_on_imports_has_looked(made, site, ask):
    register("made.stopped", "Stopped", Limits, lambda look: [], source="made", every_look=True)

    def no_day(workspace, site_id):
        raise CannotSay("The first import hasn't finished.")

    source("made", "Made up", no_day)
    go(site, brought=False)
    assert ask(site=str(site.id))["notes"] == ["Hasn't looked yet: Clicks fell."]
    go(site)
    assert ask(site=str(site.id))["notes"] == [
        "Can't answer yet: Clicks fell. The first import hasn't finished."
    ]


def test_only_a_token_from_someone_who_sees_alerts_reads_them(client, place):
    here = Site.objects.create(workspace=place["a"], name="Here", home="https://here.example.com/")
    now = timezone.now()
    mine, theirs = (
        Alert.objects.create(
            workspace=w, site=s, check_name="x", severity="look", title=t, updated=now, changed=now
        )
        for w, s, t in (
            (place["a"], here, "Mine"),
            (
                place["b"],
                Site.objects.create(workspace=place["b"], name="B", home="https://b.example.com/"),
                "B",
            ),
        )
    )
    people = place["people"]
    for who, status in (("owner", 200), ("admin", 200), ("member", 403), ("viewer", 403)):
        said = head(place["a"], people[who])
        assert client.get("/api/v1/alerts", headers=said).status_code == status
        assert client.get(f"/api/v1/alerts/{mine.id}", headers=said).status_code == status
    said = head(place["a"], people["owner"])
    assert [a["title"] for a in client.get("/api/v1/alerts", headers=said).json()["alerts"]] == ["Mine"]
    assert client.get(f"/api/v1/alerts/{theirs.id}", headers=said).status_code == 404
    assert client.get("/api/v1/alerts", {"site": str(theirs.site_id)}, headers=said).status_code == 404
