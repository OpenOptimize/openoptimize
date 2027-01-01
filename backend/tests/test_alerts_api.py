# ruff: noqa: F811 - fixtures from other tests
"""The Alerts screens (docs/decisions/0212). The checks and their figures are made up."""

from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone

from accounts.models import Workspace
from alerts import registry
from alerts.models import Alert, SiteCheck
from alerts.registry import GOOD, LOOK, WATCH, Figure, Found, Item, Point, What
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import send
from .test_alerts import DAY, MONDAY, go, made, site  # noqa: F401
from .test_workspace_access import _login, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


def listed(client, code: int = 200, **asked) -> dict:
    said = client.get("/api/alerts", asked)
    assert said.status_code == code, said.content
    return said.json()


def titles(client, **asked) -> list[str]:
    return [row["title"] for row in listed(client, **asked)["rows"]]


def put(client, site, status: int = 200, check: str = "made.fell", **body) -> dict:
    said = send(client, "put", f"/api/sites/{site.id}/alerts/checks/{check}", {"on": True, **body})
    assert said.status_code == status, said.content
    return said.json()


def to(client, alerts, status: str, code: int = 200, **more) -> dict:
    ids = [str(getattr(a, "id", a)) for a in alerts]
    said = send(client, "post", "/api/alerts/mark", {"alerts": ids, "status": status, **more})
    assert said.status_code == code, said.content
    return said.json()


def finds(made, site, *found: Found) -> None:
    made.found = lambda look: list(found)
    go(site)
    made.day += DAY


def test_open_alerts_come_by_how_serious_they_are(made, site, owner):
    good, watch = Found("Up", GOOD, subject="g"), Found("Watch it", WATCH, subject="w")
    fell = Figure("Clicks", 40, 80)
    look = Found("Fell", LOOK, subject="l", figures=[Figure("Pages", 2), fell], began=MONDAY)
    finds(made, site, good, watch, look)
    said = listed(owner)
    assert [row["title"] for row in said["rows"]] == ["Fell", "Watch it", "Up"]
    assert said["rows"][0]["figure"] == {"name": "Clicks", "now": 40, "before": 80, "unit": "", "better": ""}
    assert said["rows"][1]["figure"] is None
    assert (said["rows"][0]["began"], said["rows"][0]["site"]) == ("2026-06-01", str(site.id))
    assert said["counts"] == {"open": 3, "resolved": 0, "dismissed": 0, "snoozed": 0}
    assert said["checks"] == {"made.fell": "Clicks fell"}
    assert titles(owner, severity="good") == ["Up"]
    assert titles(owner, check="made.other") == []
    assert (said["checked"], said["waiting"]) == (None, [])
    assert listed(owner, site=site.id)["checked"] == "2026-06-01"
    assert owner.get("/api/alerts/counts").json() == [
        {"site": str(site.id), "look": 1, "watch": 1, "good": 1}
    ]


def test_why_a_check_cannot_answer_is_said_for_its_site(made, site, owner):
    def cannot(look):
        raise registry.CannotSay("Some days are missing.")

    made.found = cannot
    go(site)
    waiting = [{"site": str(site.id), "title": "Clicks fell", "why": "Some days are missing."}]
    assert listed(owner, site=site.id)["waiting"] == waiting
    # And in the list of every site, or an empty one there would read as all being well.
    said = listed(owner)
    assert (said["waiting"], said["checked"]) == (waiting, None)
    put(owner, site, on=False)
    assert listed(owner, site=site.id)["waiting"] == []


def test_one_alert_has_its_chart_and_the_pages_behind_it(made, site, owner):
    now = timezone.now()
    page = Page.objects.create(
        workspace=site.workspace,
        address="https://example.com/a",
        title="A page",
        first_seen=now,
        last_seen=now,
    )
    PageUrl.objects.create(
        workspace=site.workspace, page=page, key="example.com/a", host="example.com", path="/a"
    )
    SitePage.objects.create(workspace=site.workspace, site=site, page=page)
    clicks = [Figure("Clicks", 1, 5)]
    items = [
        Item(What.PAGE, page.address, clicks, page=page.id),
        Item(What.PAGE, "https://example.com/deleted", clicks, page=uuid4()),
        Item(What.SEARCH, "a search", clicks),
    ]
    points = [Point(MONDAY, 3), Point(MONDAY + DAY, None)]
    finds(made, site, Found("Fell", LOOK, items=items, series=points, series_name="Clicks", notes=["Note."]))
    said = owner.get(f"/api/alerts/{Alert.objects.get().id}").json()
    assert [i["name"] for i in said["items"]] == [page.address, "https://example.com/deleted", "a search"]
    assert (said["items"][0]["page"]["title"], said["items"][0]["page"]["now"]) == ("A page", None)
    assert [i["page"] for i in said["items"][1:]] == [None, None]
    assert said["series"]["name"] == "Clicks" and said["series"]["points"][1]["value"] is None
    assert (said["notes"], said["check_title"], said["items_total"]) == (["Note."], "Clicks fell", 3)
    (row,) = [r for r in listed(owner)["rows"] if r["id"] == said["id"]]
    assert row["kind"] == said["kind"] == said["items"][0]["kind"]
    assert (row["names"], row["items_total"]) == ([i["name"] for i in said["items"]], 3)
    assert said["cost"] > said["cost_paid"] > 0
    # Without a chart there is nothing to draw.
    finds(made, site, Found("Fell", LOOK))
    assert owner.get(f"/api/alerts/{Alert.objects.get().id}").json()["series"] is None
    assert owner.get(f"/api/alerts/{uuid4()}").status_code == 404


def test_alerts_are_dealt_with_and_opened_again(made, site, owner):
    finds(made, site, Found("One", LOOK, subject="1"), Found("Two", LOOK, subject="2"))
    one, two = Alert.objects.order_by("subject")
    assert to(owner, [one, two], "dismissed") == {"changed": 2}
    assert titles(owner) == [] and len(titles(owner, status="dismissed")) == 2
    row = listed(owner, status="dismissed")["rows"][0]
    assert row["changed_by"] and not row["over"]
    to(owner, [one], "open")
    assert titles(owner) == ["One"]
    assert "later day" in to(owner, [one], "snoozed", 400)["detail"]
    to(owner, [one], "snoozed", until=(timezone.now() + timedelta(days=7)).isoformat())
    assert titles(owner) == [] and titles(owner, status="snoozed") == ["One"]
    # It ends on time, even when no new day of data has come in.
    Alert.objects.filter(id=one.id).update(snoozed_until=timezone.now() - timedelta(minutes=1))
    assert titles(owner) == ["One"] and titles(owner, status="snoozed") == []
    assert listed(owner)["rows"][0]["status"] == "open"
    to(owner, [uuid4()], "resolved", 404)
    finds(made, site)
    assert listed(owner, status="resolved")["rows"][0]["over"]


def test_the_list_comes_in_pages(made, site, owner):
    finds(made, site, *[Found(f"n{n}", LOOK, subject=str(n)) for n in range(60)])
    first, second = listed(owner), listed(owner, page=2)
    assert (len(first["rows"]), len(second["rows"]), first["total"]) == (50, 10, 60)
    assert not {r["id"] for r in first["rows"]} & {r["id"] for r in second["rows"]}
    assert listed(owner, page=9)["page"] == 2


def test_each_check_has_its_own_settings_for_a_site(made, site, owner):
    (said,) = owner.get(f"/api/sites/{site.id}/alerts/checks").json()
    assert (said["on"], said["source"], said["day"]) == (True, "Made up", None)
    percent, least = said["limits"]
    assert percent == {
        "name": "percent",
        "title": "Fell by at least (%)",
        "value": 20.0,
        "usual": 20.0,
        "least": None,
        "most": 100,
        "whole": False,
    }
    assert (least["least"], least["most"], least["whole"]) == (1, None, True)
    saved = put(owner, site, limits={"percent": 50, "least": 10})
    assert [x["value"] for x in saved["limits"]] == [50, 10]
    assert SiteCheck.objects.get().limits == {"percent": 50}
    assert "Fell by at least" in put(owner, site, 400, limits={"percent": 200})["detail"]
    assert "no setting" in put(owner, site, 400, limits={"other": 1})["detail"]
    put(owner, site, 404, check="made.none")
    finds(made, site, Found("Fell", LOOK))
    assert put(owner, site, on=False)["on"] is False
    assert titles(owner) == []


def test_only_owners_and_admins_see_alerts(place, made):
    site = Site.objects.create(workspace=place["a"], name="Ours", home="https://example.com/")
    finds(made, site, Found("Fell", LOOK))
    alert = Alert.objects.get()
    for role in ("member", "viewer", "guest"):
        client = _login(place["people"][role].email)
        for path in ("/api/alerts", "/api/alerts/counts", f"/api/alerts/{alert.id}"):
            assert client.get(path).status_code == 403, (role, path)
        assert client.get(f"/api/sites/{site.id}/alerts/checks").status_code == 403
        to(client, [alert], "resolved", 403)
        put(client, site, 403, on=False)
    assert titles(_login("ada@example.com")) == ["Fell"]


def test_another_workspaces_alerts_are_not_there(made, site, owner):
    finds(made, site, Found("Fell", LOOK))
    other = Workspace.objects.create(name="Other", organisation=site.workspace.organisation)
    Alert.objects.update(workspace=other)
    alert = Alert.objects.get()
    assert titles(owner) == [] and owner.get("/api/alerts/counts").json() == []
    assert owner.get(f"/api/alerts/{alert.id}").status_code == 404
    to(owner, [alert], "resolved", 404)
    Site.objects.filter(id=site.id).update(workspace=other)
    listed(owner, 404, site=site.id)
    assert owner.get(f"/api/sites/{site.id}/alerts/checks").status_code == 404
    put(owner, site, 404, on=False)
