"""The Analytics screen (docs/decisions/0143). Every page, source and number here is made up."""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta

import pytest
from django.utils import timezone

from analytics import kinds
from analytics.models import (
    AnalyticsGap,
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    AnalyticsSource,
    HostDay,
    KeyEventDay,
    Kind,
    LandingChannelDay,
    LandingCountryDay,
    LandingDay,
    LandingDeviceDay,
    LandingSourceDay,
    SiteAnalytics,
)
from sites.addresses import page_key
from sites.models import Page, PageUrl, Site, SitePage

from .test_site_pages import make_site

# The screen only reads. What fills the tables here isn't the import, and keeps no order.
pytestmark = [pytest.mark.django_db, pytest.mark.no_lock_order_check]

TODAY = datetime.now(UTC).date()
HOST = "www.example.com"
FIGURES = ("sessions", "engaged", "seconds", "new_people", "key_events", "revenue")
LANDING = (Kind.LANDING, Kind.CHANNEL, Kind.SOURCE, Kind.COUNTRY, Kind.DEVICE, Kind.EVENT, Kind.HOST)


def ago(days: int) -> date:
    return TODAY - timedelta(days=days)


class Held:
    """A property of a site, filled in without asking Google."""

    def __init__(self, site: str, number: str = "1", currency: str = "AUD", days=range(1, 61)) -> None:
        self.ws = Site.objects.get(id=site).workspace
        self.currency = currency
        self.p = AnalyticsProperty.objects.create(
            workspace=self.ws, number=number, name=f"Property {number}", zone="Etc/UTC", status="done",
            imported_at=timezone.now(), first_asked_at=timezone.now(), since=ago(max(days)),
        )  # fmt: skip
        SiteAnalytics.objects.create(workspace=self.ws, site_id=site, property=self.p)
        self.parts(LANDING, days)

    def parts(self, which, days, **more) -> None:
        now = timezone.now()
        AnalyticsPart.objects.bulk_create(
            AnalyticsPart(
                workspace=self.ws, property=self.p, kind=kind, day=ago(n), imported=now, asked=now,
                currency=self.currency, **more,
            )
            for kind in which
            for n in days
        )  # fmt: skip

    def visit(
        self, days_ago: int, path: str = "/guide",
        channel: str = "Organic Search", source=("google", "organic"),
        country: str = "AU", device: str = "mobile", event: str = "", host: str = HOST, **figures,
    ) -> None:  # fmt: skip
        own = {"workspace": self.ws, "property": self.p}
        key = f"{host}{path}" if path else ""
        came, _ = AnalyticsSource.objects.get_or_create(
            **own, digest=" ".join(source), defaults={"source": source[0], "medium": source[1]}
        )
        place, _ = AnalyticsPlace.objects.get_or_create(
            **own, digest=f"{host}{path}", defaults={"key": key, "host": host, "path": path}
        )
        said = {**dict.fromkeys(FIGURES, 0), "sessions": 1, **figures}
        row = {**own, "day": ago(days_ago), "place": place, **said}
        LandingDay.objects.create(**row)
        LandingChannelDay.objects.create(**row, channel=channel)
        LandingSourceDay.objects.create(**row, source=came)
        LandingCountryDay.objects.create(**row, country=country)
        LandingDeviceDay.objects.create(**row, device=device)
        if event:
            only = {k: row[k] for k in ("workspace", "property", "day", "place", "key_events")}
            KeyEventDay.objects.create(**only, event=event)


@pytest.fixture
def site(owner) -> str:
    return make_site(owner, home=f"https://{HOST}/")["id"]


def get(client, site: str, tail: str = "", status: int = 200, **asked) -> dict:
    said = client.get(f"/api/sites/{site}/visits{tail}", asked)
    assert said.status_code == status, said.content
    return said.json()


def table(client, site: str, by: str, **asked) -> dict:
    return get(client, site, "/table", by=by, **asked)


def sessions(said: dict) -> dict[str, int]:
    return {row["name"]: row["now"]["sessions"] for row in said["rows"]}


# --- totals and the chart -----------------------------------------------------------------


def test_nothing_connected_and_nothing_imported_are_told_apart(owner, site):
    assert get(owner, site)["search"]["state"] == "connect"
    get(owner, site, "/table", 400)
    held = Held(site)
    AnalyticsPart.objects.all().delete()
    assert get(owner, site)["search"]["state"] == "waiting"
    AnalyticsProperty.objects.filter(id=held.p.id).update(status="importing", imported_at=None, days_total=9)
    said = get(owner, site)["search"]
    assert (said["state"], said["importing"], said["days_total"]) == ("importing", True, 9)
    AnalyticsProperty.objects.filter(id=held.p.id).update(imported_at=timezone.now())
    said = get(owner, site)["search"]
    assert (said["importing"], said["updating"]) == (False, True)


def test_totals_are_worked_out_after_adding_up(owner, site):
    held = Held(site)
    held.visit(4, sessions=3, engaged=3, seconds=90, new_people=2, key_events=0.5, revenue=10.5)
    held.visit(5, sessions=1, engaged=0, seconds=10, new_people=1, key_events=0.25)
    held.visit(35, sessions=2, engaged=1)
    said = get(owner, site)
    assert said["chart"]["now"] == {
        "sessions": 4, "new_people": 3, "engagement": 0.75, "time": 25.0, "key_events": 0.75, "revenue": 10.5,
    }  # fmt: skip
    assert said["chart"]["before"]["sessions"] == 2 and said["chart"]["before"]["engagement"] == 0.5
    assert said["measures"] == ["sessions", "new_people", "engagement", "key_events", "revenue"]
    assert (said["currency"], said["revenue_unknown"]) == ("AUD", "")
    # A rate of no visits isn't 0.
    empty = [p for p in said["chart"]["points"] if p["start"] == ago(6).isoformat()][0]
    assert empty["now"]["sessions"] == 0 and empty["now"]["engagement"] is None


def test_the_newest_days_are_drawn_and_not_counted(owner, site):
    held = Held(site)
    held.visit(1, sessions=50)
    held.visit(3, sessions=2)
    said = get(owner, site)
    assert said["search"]["last"] == ago(3).isoformat()
    assert said["chart"]["now"]["sessions"] == 2
    assert [(d["day"], d["sessions"]) for d in said["chart"]["changing"]] == [
        (ago(2).isoformat(), 0),
        (ago(1).isoformat(), 50),
    ]
    # Not beside older dates, where they would hang in the air.
    older = f"{ago(20)}_{ago(10)}"
    assert get(owner, site, range=older)["chart"]["changing"] == []


def test_a_property_with_only_new_days_still_shows_them(owner, site):
    Held(site, days=[1]).visit(1, sessions=5)
    said = get(owner, site)
    assert said["chart"]["now"]["sessions"] == 5 and said["chart"]["changing"] == []
    # The days before it was set up aren't missing, as no import could bring them.
    assert said["search"]["missing"] is None


def test_weeks_are_never_followed_by_single_days(owner, site):
    held = Held(site, days=range(1, 201))
    held.visit(1, sessions=9)
    for span, drawn in ((100, 2), (101, 0)):
        said = get(owner, site, range=f"{ago(2 + span)}_{ago(3)}", compare="none")
        assert len(said["chart"]["changing"]) == drawn


def test_a_newest_day_a_split_lacks_is_not_drawn_as_nought(owner, site):
    held = Held(site)
    held.visit(2, sessions=9)
    AnalyticsPart.objects.filter(kind=Kind.CHANNEL, day=ago(1)).delete()
    whole = get(owner, site)["chart"]["changing"]
    cut = get(owner, site, cut="channel", value="Organic Search")["chart"]["changing"]
    assert [d["day"] for d in whole] == [str(ago(2)), str(ago(1))]
    assert [(d["day"], d["sessions"]) for d in cut] == [(str(ago(2)), 9)]


def test_a_newest_day_not_in_keeps_its_place_before_a_later_one(owner, site):
    held = Held(site)
    held.visit(1, sessions=9)
    AnalyticsPart.objects.filter(day=ago(2)).delete()
    said = get(owner, site)["chart"]["changing"]
    assert [(d["day"], d["missing"], d["sessions"]) for d in said] == [
        (str(ago(2)), True, None),
        (str(ago(1)), False, 9),
    ]


def test_a_split_not_in_for_these_dates_is_never_nought(owner, site):
    held = Held(site)
    held.visit(5, sessions=3)
    held.visit(12, sessions=2)
    sources = AnalyticsPart.objects.filter(kind=Kind.SOURCE)
    sources.filter(day=ago(4)).delete()
    said = get(owner, site, "/page", range="7", name=f"{HOST}/guide")
    assert said["lacks"] == [{"by": "sources", "absent": False, "missing": 1}]
    # Those lists aren't compared, so a day lacking only from the older dates isn't said.
    AnalyticsPart.objects.filter(kind=Kind.CHANNEL, day=ago(12)).delete()
    assert get(owner, site, "/page", range="7", name=f"{HOST}/guide")["lacks"] == said["lacks"]
    sources.filter(day__gte=ago(9)).delete()
    said = table(owner, site, "sources", range="7")
    assert (said["absent"], said["rows"], said["total"]) == (True, [], 0)
    assert owner.get(f"/api/sites/{site}/visits.csv?by=sources&range=7").status_code == 400
    said = get(owner, site, "/page", range="7", name=f"{HOST}/guide")
    assert said["sources"] == [] and said["now"]["sessions"] == 3
    assert [(one["by"], one["absent"]) for one in said["lacks"]] == [("sources", True)]


def test_a_day_that_was_not_held_is_nothing_to_compare_with(owner, site):
    held = Held(site)
    held.visit(5, sessions=3)
    held.visit(6, sessions=3)
    AnalyticsPart.objects.filter(day=ago(5 + 28)).delete()
    rows = {row["name"]: row["before"] for row in table(owner, site, "dates")["rows"]}
    assert rows[str(ago(5))] is None and rows[str(ago(6))]["sessions"] == 0
    # Nor is one past the end of shorter dates.
    dates = {"range": f"{ago(12)}_{ago(3)}", "compare": f"{ago(30)}_{ago(28)}"}
    rows = {row["name"]: row["before"] for row in table(owner, site, "dates", **dates)["rows"]}
    assert sum(before is not None for before in rows.values()) == 3
    table(owner, site, "dates", show="growing")


def test_a_split_not_held_before_is_never_growth(owner, site):
    held = Held(site)
    held.visit(5, sessions=3)
    held.visit(40, sessions=2)
    older = AnalyticsPart.objects.filter(kind=Kind.COUNTRY, day__lt=ago(30))
    older.filter(day=ago(40)).delete()
    assert table(owner, site, "countries")["missing"] == 1
    older.delete()
    said = table(owner, site, "countries")
    assert said["rows"][0]["before"] is None and said["missing"] == 28
    assert table(owner, site, "countries", show="growing")["rows"] == []
    assert table(owner, site, "channels")["rows"][0]["before"]["sessions"] == 2


def test_a_property_google_has_nothing_for_makes_nothing_short(owner, site):
    Held(site).visit(5, sessions=3)
    empty = Held(site, "2")
    AnalyticsPart.objects.filter(property=empty.p).delete()
    AnalyticsProperty.objects.filter(id=empty.p.id).update(since=None)
    assert get(owner, site)["left_out"]["short"] == 0


def test_a_currency_that_changed_in_the_newest_days_is_unknown(owner, site):
    held = Held(site)
    held.visit(5, revenue=10)
    held.visit(1, revenue=20)
    held.visit(2, revenue=30)
    days = {d["day"]: d["revenue"] for d in get(owner, site)["chart"]["changing"]}
    assert days == {str(ago(2)): 30, str(ago(1)): 20}
    AnalyticsPart.objects.filter(day=ago(1)).update(currency="USD")
    said = get(owner, site)["chart"]
    assert {d["revenue"] for d in said["changing"]} == {None} and said["now"]["revenue"] == 10


def test_what_postgres_cannot_hold_does_no_harm(owner, site):
    Held(site).visit(5)
    assert table(owner, site, "pages", cut="channel", value="\0")["total"] == 0
    get(owner, site, cut="channel", value="a\0")
    get(owner, site, "/page", 400, name="\0")


def test_a_day_that_never_came_in_is_missing_and_not_nought(owner, site):
    held = Held(site)
    held.visit(5)
    AnalyticsPart.objects.filter(kind=Kind.LANDING, day=ago(6)).delete()
    said = get(owner, site)
    points = {p["start"]: p["now"] for p in said["chart"]["points"]}
    assert points[ago(6).isoformat()] is None and points[ago(7).isoformat()]["sessions"] == 0
    assert said["search"]["missing"] == {"days": 1, "first": ago(6).isoformat(), "last": ago(6).isoformat()}
    assert said["search"]["empty"] == [ago(6).isoformat()]
    dates = [row["name"] for row in table(owner, site, "dates")["rows"]]
    assert ago(6).isoformat() not in dates and dates[0] == ago(3).isoformat() and len(dates) == 27


def test_what_google_leaves_out_is_said(owner, site):
    held = Held(site)
    held.visit(5, path="", sessions=7)
    held.visit(5, sessions=2)
    AnalyticsPart.objects.filter(day__in=[ago(5), ago(6)]).update(held_back=True)
    AnalyticsPart.objects.filter(day=ago(5)).update(rolled_up=True, sampled=True)
    said = get(owner, site)
    assert said["chart"]["now"]["sessions"] == 2
    assert said["left_out"] == {"short": 0, "sampled": 1, "held_back": 2, "rolled_up": 1, "nowhere": 7}


def test_one_of_two_properties_missing_a_day_is_said(owner, site):
    Held(site).visit(5)
    two = Held(site, "2", days=range(1, 21))
    # Before it was set up it has nothing to give.
    assert get(owner, site)["left_out"]["short"] == 0
    AnalyticsPart.objects.filter(property=two.p, day=ago(7)).delete()
    assert get(owner, site)["left_out"]["short"] == 1


# --- revenue ------------------------------------------------------------------------------


def test_a_site_that_sells_nothing_shows_no_revenue(owner, site):
    Held(site).visit(5)
    said = get(owner, site)
    assert "revenue" not in said["measures"]
    assert "Revenue" not in owner.get(f"/api/sites/{site}/visits.csv?by=pages").content.decode()


def test_hidden_revenue_is_unknown_wherever_it_shows(owner, site):
    held = Held(site)
    held.visit(5, revenue=None)
    held.visit(6, path="/shop", revenue=9)
    AnalyticsPart.objects.filter(day=ago(5)).update(revenue_hidden=True)
    said = get(owner, site)
    assert said["chart"]["now"]["revenue"] is None and said["revenue_unknown"] == "hidden"
    points = {p["start"]: p["now"]["revenue"] for p in said["chart"]["points"]}
    assert points[ago(5).isoformat()] is None and points[ago(6).isoformat()] == 9
    rows = {r["name"]: r["now"]["revenue"] for r in table(owner, site, "pages", sort="revenue")["rows"]}
    assert rows == {f"{HOST}/shop": 9, f"{HOST}/guide": None}


def test_two_currencies_are_never_added_up(owner, site):
    Held(site).visit(5, revenue=10)
    Held(site, "2", "USD").visit(6, path="/shop", revenue=20)
    said = get(owner, site)
    assert said["chart"]["now"]["revenue"] is None and said["revenue_unknown"] == "currencies"
    assert {r["now"]["revenue"] for r in table(owner, site, "pages")["rows"]} == {None}


def test_a_changed_currency_is_never_compared(owner, site):
    held = Held(site)
    held.visit(5, revenue=10)
    held.visit(35, revenue=20)
    AnalyticsPart.objects.filter(day__lte=ago(31)).update(currency="USD")
    said = get(owner, site)
    assert (said["chart"]["now"]["revenue"], said["chart"]["before"]["revenue"]) == (10, None)
    assert (said["currency"], said["revenue_unknown"]) == ("AUD", "currencies")
    [row] = table(owner, site, "pages")["rows"]
    assert (row["now"]["revenue"], row["before"]["revenue"]) == (10, None)


# --- lists --------------------------------------------------------------------------------


def fill(site: str) -> Held:
    held = Held(site)
    held.visit(4, sessions=5, engaged=1, key_events=2, event="sign_up")
    held.visit(
        4, path="/shop", channel="Referral", source=("news.example", "referral"), device="desktop", sessions=3
    )
    held.visit(5, path="/shop", country="NZ", sessions=1, key_events=1, event="purchase")
    held.visit(33, path="/old", channel="Direct", source=("(direct)", "(none)"), country="", sessions=4)
    return held


def test_every_list_splits_the_same_visits(owner, site):
    fill(site)
    assert sessions(table(owner, site, "channels")) == {"Organic Search": 6, "Referral": 3, "Direct": 0}
    assert sessions(table(owner, site, "sources"))["news.example / referral"] == 3
    assert sessions(table(owner, site, "countries")) == {"AU": 8, "NZ": 1, "": 0}
    assert sessions(table(owner, site, "devices")) == {"mobile": 6, "desktop": 3}
    assert sessions(table(owner, site, "pages")) == {f"{HOST}/guide": 5, f"{HOST}/shop": 4, f"{HOST}/old": 0}
    events = table(owner, site, "events")
    assert [(r["name"], r["now"]["key_events"]) for r in events["rows"]] == [("sign_up", 2), ("purchase", 1)]
    # Google doesn't say how many visits had one, so nor does this.
    assert events["rows"][0]["now"]["sessions"] is None and events["whole"] == 3
    # A day is beside the one as far into its own dates.
    days = {r["name"]: r for r in table(owner, site, "dates")["rows"]}
    assert days[ago(5).isoformat()]["before"]["sessions"] == 4


def test_narrowing_keeps_to_what_google_split(owner, site):
    fill(site)
    said = get(owner, site, cut="channel", value="Referral")
    assert said["chart"]["now"]["sessions"] == 3 and said["lists"] == ["pages", "dates"]
    assert sessions(table(owner, site, "pages", cut="channel", value="Referral")) == {f"{HOST}/shop": 3}
    source = {"cut": "source", "value": "google / organic"}
    assert get(owner, site, **source)["chart"]["now"]["sessions"] == 6
    event = {"cut": "event", "value": "purchase"}
    said = get(owner, site, **event)
    assert said["measures"] == ["key_events"] and said["chart"]["now"]["key_events"] == 1
    assert said["chart"]["now"]["sessions"] is None
    [row] = table(owner, site, "pages", **event)["rows"]
    assert (row["name"], row["now"]["key_events"]) == (f"{HOST}/shop", 1)
    get(owner, site, "/table", 400, by="devices", cut="channel", value="Referral")


def test_searching_growing_and_order(owner, site):
    fill(site)
    assert list(sessions(table(owner, site, "pages", q="SHOP"))) == [f"{HOST}/shop"]
    assert list(sessions(table(owner, site, "pages", show="declining"))) == [f"{HOST}/old"]
    assert list(sessions(table(owner, site, "pages", show="growing"))) == [f"{HOST}/guide", f"{HOST}/shop"]
    # Unknown last, whichever way it goes.
    for direction, first in (("asc", f"{HOST}/shop"), ("desc", f"{HOST}/guide")):
        rows = list(sessions(table(owner, site, "pages", sort="engagement", direction=direction)))
        assert (rows[0], rows[-1]) == (first, f"{HOST}/old")
    assert list(sessions(table(owner, site, "pages", sort="name"))) == sorted(
        sessions(table(owner, site, "pages"))
    )
    assert table(owner, site, "pages", page=99)["page"] == 1


def test_a_list_google_refuses_says_so(owner, site):
    held = fill(site)
    AnalyticsPart.objects.filter(kind=Kind.COUNTRY).delete()
    said = table(owner, site, "countries")
    assert (said["absent"], said["refused"]) == (True, False)
    until = timezone.now() + timedelta(days=1)
    AnalyticsGap.objects.create(
        workspace=held.ws, property=held.p, kind=Kind.COUNTRY, why="refused", until=until
    )
    assert table(owner, site, "countries")["refused"]
    AnalyticsPart.objects.filter(kind=Kind.DEVICE, day=ago(9)).delete()
    assert table(owner, site, "devices")["missing"] == 1


def test_two_properties_with_one_page_give_one_row(owner, site):
    one, two = Held(site), Held(site, "2")
    one.visit(5, sessions=3)
    two.visit(6, sessions=4)
    # Both counted this one.
    one.visit(7, sessions=5)
    two.visit(7, sessions=6)
    for held, day, count in ((one, 5, 3), (two, 6, 4), (one, 7, 5), (two, 7, 6)):
        row = {
            **dict.fromkeys((*FIGURES, "people", "active", "views", "scrolled"), 0),
            "sessions": count,
            "workspace": held.ws,
            "property": held.p,
            "host": HOST,
            "day": ago(day),
        }
        HostDay.objects.create(**row)
    assert sessions(table(owner, site, "pages")) == {f"{HOST}/guide": 13}


# --- pages --------------------------------------------------------------------------------


def test_a_landing_page_leads_to_the_site_s_own_page_without_search_console(owner, site):
    held = fill(site)
    address = f"https://{HOST}/guide"
    now = timezone.now()
    page = Page.objects.create(
        workspace=held.ws, address=address, title="A guide", first_seen=now, last_seen=now
    )
    key, host, path = page_key(address)
    PageUrl.objects.create(workspace=held.ws, page=page, key=key, host=host, path=path)
    SitePage.objects.create(workspace=held.ws, site_id=site, page=page)
    rows = {r["name"]: r for r in table(owner, site, "pages")["rows"]}
    assert rows[f"{HOST}/guide"]["page"]["title"] == "A guide"
    assert rows[f"{HOST}/guide"]["address"] == address
    # One the site doesn't know still has its address.
    assert rows[f"{HOST}/shop"]["page"] is None and rows[f"{HOST}/shop"]["address"] == f"https://{HOST}/shop"


def test_one_page_over_time_and_what_it_is_made_up_of(owner, site):
    fill(site)
    said = get(owner, site, "/page", name=f"{HOST}/shop")
    assert said["now"]["sessions"] == 4 and len(said["points"]) == 28
    assert {r["name"]: r["now"]["sessions"] for r in said["channels"]} == {"Referral": 3, "Organic Search": 1}
    assert [(r["name"], r["now"]["key_events"]) for r in said["events"]] == [("purchase", 1)]
    get(owner, site, "/page", 400)


# --- the download, and who may --------------------------------------------------------------


def test_the_download_has_every_row_and_nothing_that_runs(owner, site):
    held = fill(site)
    held.visit(4, source=("=1+1", "x"), revenue=5)
    said = owner.get(f"/api/sites/{site}/visits.csv?by=sources").content.decode("utf-8-sig")
    head, *rows = csv.reader(io.StringIO(said))
    assert head[0] == "Source / medium" and "Revenue (AUD)" in head and "Sessions before" in head
    assert "'=1+1 / x" in [row[0] for row in rows]
    pages = owner.get(f"/api/sites/{site}/visits.csv?by=pages").content.decode("utf-8-sig")
    assert f"https://{HOST}/guide" in pages


def test_another_site_s_pages_are_never_counted(owner, site):
    held = fill(site)
    other = make_site(owner, home="https://other.example/", name="Other")["id"]
    SiteAnalytics.objects.create(workspace=held.ws, site_id=other, property=held.p)
    held.visit(4, path="/hello", host="other.example", sessions=9)
    assert get(owner, other)["chart"]["now"]["sessions"] == 9
    assert get(owner, site)["chart"]["now"]["sessions"] == 9
    assert sessions(table(owner, other, "pages")) == {"other.example/hello": 9}


def test_every_kind_split_by_page_has_a_list():
    from analytics.visits import LISTS

    used = {split.kind for split in LISTS.values()}
    assert {kind for kind, spec in kinds.SPECS.items() if spec.placed} - {Kind.PAGE, Kind.NOT_FOUND} == used
