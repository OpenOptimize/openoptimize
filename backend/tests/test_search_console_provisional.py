"""Google's newest days, before they are final: docs/decisions/0085. Every address, query and
number here is made up, and Google is the stand-in of `test_search_console`."""

from datetime import timedelta

import httpx
import pytest
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import console, figures, importing, kinds, pages, properties, provisional
from googledata.figures import Counted
from googledata.models import (
    PageDay,
    Property,
    ProvisionalDay,
    ProvisionalPage,
    SearchAddress,
    SearchDay,
    SearchPart,
    SiteProperty,
    Source,
    WorkspaceConnection,
)

from .helpers import send
from .test_google_connection import connect
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    AU,
    DOMAIN,
    WWW,
    erase,
    error,
    fake,
    path,
    site_for,
    use,
)

pytestmark = pytest.mark.django_db(transaction=True)

TODAY = properties.google_today()
D1, D2, D3, D4 = (TODAY - timedelta(days=n) for n in (4, 3, 2, 1))
ROW = (f"{AU}guide", "a", "aus", 1, 10, 2.0)
SHOP = ("https://shop.example.com/", "b", "aus", 5, 50, 1.0)
KINDS = (
    properties.IMPORT_JOB,
    properties.REMOVE_JOB,
    properties.CHECK_JOB,
    properties.PROVISIONAL_JOB,
    properties.JOIN_JOB,
)


def work() -> None:
    while jobs.run_next(KINDS):
        pass


def fetch(client, site: str) -> dict:
    assert send(client, "post", path(site, "/import"), {"months": 1}).status_code == 200
    work()
    return client.get(path(site)).json()["properties"][0]


def next_look() -> None:
    Schedule.objects.update(due=timezone.now() - timedelta(minutes=1))
    schedules.tick()
    work()


def final_by(fake, day) -> None:  # noqa: F811
    """What Google has made final so far: later days are only given to one that asks for all."""
    fake.final_until = day


def sums(rows) -> tuple:
    found = rows.aggregate(c=Sum("clicks"), i=Sum("impressions"))
    return found["c"], found["i"]


def early(site: str, source: Source = Source.WEB):
    return figures.provisional_figures(Workspace.objects.get(), site, source)


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(AU, {D1: [ROW], D2: [ROW], D3: [ROW, ROW]})
    final_by(fake, D1)
    site = site_for(owner, AU)
    use(owner, site, AU)
    return site


def test_the_newest_days_are_kept_apart_and_said_to_be_provisional(owner, fake, site):  # noqa: F811
    row = fetch(owner, site)
    assert (row["status"], row["days"], row["last"]) == ("done", 1, str(D1))
    assert row["provisional"] == {"first": str(D2), "last": str(D3)}
    found = early(site)
    assert (found.counted, found.days, sums(found.rows)) == (Counted.PROPERTY, [D2, D3], (3, 30))
    # Google says which it is still counting. The other is only yet to be made final.
    assert found.changing == [D3]
    assert set(ProvisionalPage.objects.values_list("day", "impressions")) == {(D2, 10), (D3, 20)}
    # Only totals and pages are asked for, never searches.
    asked = {tuple(b["dimensions"]) for _s, b in fake.asked if b["dataState"] == "all"}
    assert asked == {("date",), ("page",)}


def test_nothing_else_ever_counts_one(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    ws = Workspace.objects.get()
    assert sums(figures.page_days(ws, site)) == (1, 10)
    assert pages.summary(ws, site)["last"] == D1
    for by in figures.By:
        assert sums(figures.site_figures(ws, site, Source.WEB, by, D1, TODAY).rows) == (1, 10), by
    assert not SearchPart.objects.filter(day__gt=D1).exists()
    assert not SearchDay.objects.filter(day__gt=D1).exists()


def test_a_final_day_takes_the_place_of_the_copy(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    fake.rows[AU][D2] = [ROW, ROW, ROW]
    final_by(fake, D2)
    fake.asked.clear()
    next_look()
    assert {b["startDate"] for _s, b in fake.asked if b["dimensions"] == ["page", "query", "country"]} == {
        str(D2)
    }
    assert sums(PageDay.objects.filter(day=D2)) == (3, 30)
    assert set(ProvisionalDay.objects.values_list("day", flat=True)) == {D3}
    assert set(ProvisionalPage.objects.values_list("day", flat=True)) == {D3}
    assert early(site).days == [D3]


def test_the_copy_goes_in_the_transaction_that_writes_the_day(owner, fake, site, monkeypatch):  # noqa: F811
    fetch(owner, site)
    final_by(fake, D2)
    seen = []
    write = importing._write_totals

    def written(job, source, days):
        left = [set(m.objects.values_list("day", flat=True)) for m in (ProvisionalDay, ProvisionalPage)]
        write(job, source, days)
        after = [set(m.objects.values_list("day", flat=True)) for m in (ProvisionalDay, ProvisionalPage)]
        if source == Source.WEB:
            seen.extend([*left, *after])

    monkeypatch.setattr(importing, "_write_totals", written)
    # With no refresh after it, what is gone went with the write.
    monkeypatch.setattr(provisional, "queue", lambda *a: None)
    next_look()
    assert seen[:4] == [{D2, D3}, {D2, D3}, {D3}, {D3}]
    assert set(ProvisionalDay.objects.values_list("day", flat=True)) == {D3}


def test_each_refresh_replaces_the_one_before(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    fake.rows[AU] = {D1: [ROW], D3: [ROW], D4: [ROW]}
    next_look()
    assert set(ProvisionalDay.objects.values_list("day", "clicks")) == {(D3, 1), (D4, 1)}
    assert set(ProvisionalPage.objects.values_list("day", flat=True)) == {D3, D4}


def test_every_source_has_its_own(owner, fake, site):  # noqa: F811
    for name, spec in kinds.SOURCES.items():
        if name != Source.WEB:
            fake.more[AU, spec.feed.type, spec.feed.ai] = {D1: [ROW], D2: [ROW]}
    fetch(owner, site)
    for name, spec in kinds.SOURCES.items():
        found = early(site, name)
        assert sums(found.rows) == ((3, 30) if name == Source.WEB else (1, 10)), name
        assert (found.rows.first().position is None) is not spec.feed.position, name


@pytest.mark.parametrize(
    "answer",
    [error("quotaExceeded"), error("forbidden"), error("invalidParameter", 400), httpx.Response(503)],
)
def test_a_refresh_that_fails_takes_nothing_from_the_import(owner, fake, site, answer):  # noqa: F811
    fetch(owner, site)
    before = set(ProvisionalPage.objects.values_list("id", flat=True))
    fake.on_query = lambda b: answer if b["dataState"] == "all" else None
    next_look()
    row = owner.get(path(site)).json()["properties"][0]
    assert (row["status"], row["error"]) == ("done", "")
    left = Job.objects.filter(status__in=("failed", "queued", "running"))
    # The checks for alerts wait for a worker thread of their own.
    assert not left.exclude(kind__in=jobs.ALERT_KINDS).exists()
    assert set(ProvisionalPage.objects.values_list("id", flat=True)) == before


def test_final_days_and_anyones_import_go_first(owner, fake, site):  # noqa: F811
    send(owner, "post", path(site, "/import"), {"months": 1})
    while Property.objects.get().status != "done":
        assert jobs.run_next((properties.IMPORT_JOB,))
    fake.add(WWW, {D1: [ROW]})
    other = site_for(owner, WWW, name="Other")
    use(owner, other, WWW)
    send(owner, "post", path(other, "/import"), {"months": 1})
    fake.asked.clear()
    assert jobs.run_next((properties.PROVISIONAL_JOB,)) and not fake.asked
    waiting = Job.objects.get(kind=properties.PROVISIONAL_JOB, status="queued")
    assert waiting.run_after > timezone.now()
    work()
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    work()
    assert ProvisionalDay.objects.filter(property__site_url=AU).exists()


def test_one_that_gives_way_part_way_does_the_rest_later(owner, fake, site):  # noqa: F811
    fake.more[AU, "discover", False] = {D1: [ROW], D2: [ROW]}
    fetch(owner, site)
    ws = Workspace.objects.get()

    def somebody(body: dict) -> None:
        if body["dataState"] == "all" and body["type"] == "discover" and body["dimensions"] == ["date"]:
            jobs.enqueue(ws, properties.IMPORT_JOB, {"property_id": str(ws.id)})

    fake.on_query = somebody
    ProvisionalDay.objects.all().delete()
    provisional.queue(ws, Property.objects.get().id)
    assert jobs.run_next((properties.PROVISIONAL_JOB,))
    assert set(ProvisionalDay.objects.values_list("source", flat=True)) == {"web"}
    waiting = Job.objects.filter(kind=properties.PROVISIONAL_JOB, status="queued")
    assert waiting.get().payload["from"] == "discover"
    fake.on_query = lambda b: None
    Job.objects.filter(kind=properties.IMPORT_JOB, status="queued").delete()
    fake.asked.clear()
    waiting.update(run_after=timezone.now())
    assert jobs.run_next((properties.PROVISIONAL_JOB,))
    assert ProvisionalDay.objects.filter(source="discover").exists()
    assert not [b for _s, b in fake.asked if b["type"] == "web"]


def test_the_next_look_does_all_of_it_again(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    ws, prop = Workspace.objects.get(), Property.objects.get()
    row = jobs.enqueue(ws, properties.PROVISIONAL_JOB, {"property_id": str(prop.id), "from": "discover"})
    provisional.queue(ws, prop.id)
    row.refresh_from_db()
    assert "from" not in row.payload
    assert Job.objects.filter(kind=properties.PROVISIONAL_JOB, status="queued").count() == 1


def test_a_slow_refresh_never_replaces_a_later_one(owner, fake, site):  # noqa: F811
    fetch(owner, site)

    def later(body: dict) -> None:
        if body["dataState"] == "all" and body["type"] == "web":
            # Another worker asked after this one, and is done already.
            ProvisionalDay.objects.update(read=timezone.now(), clicks=99)

    fake.on_query = later
    provisional.queue(Workspace.objects.get(), Property.objects.get().id)
    assert jobs.run_next((properties.PROVISIONAL_JOB,))
    assert set(ProvisionalDay.objects.filter(source="web").values_list("clicks", flat=True)) == {99}


def test_what_quota_there_is_goes_to_an_import_waiting_for_it(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    ws = Workspace.objects.get()
    Property.objects.create(workspace=ws, site_url=WWW, level="workspace", status="waiting")
    before = ProvisionalDay.objects.first().read
    provisional.queue(ws, Property.objects.get(site_url=AU).id)
    fake.asked.clear()
    assert jobs.run_next((properties.PROVISIONAL_JOB,)) and not fake.asked
    assert ProvisionalDay.objects.first().read == before
    assert not Job.objects.filter(kind=properties.PROVISIONAL_JOB, status="queued").exists()


def test_a_source_google_refuses_does_not_keep_the_others_old(owner, fake, site):  # noqa: F811
    for kind in ("image", "discover"):
        fake.more[AU, kind, False] = {D1: [ROW], D2: [ROW]}
    fetch(owner, site)
    fake.more[AU, "discover", False][D2] = [ROW, ROW]
    fake.on_query = lambda b: error("forbidden") if b["dataState"] == "all" and b["type"] == "image" else None
    provisional.queue(Workspace.objects.get(), Property.objects.get().id)
    work()
    assert sums(early(site, Source.DISCOVER).rows)[0] == 2 and early(site, Source.IMAGE).days == [D2]


def test_an_address_only_seen_before_its_day_was_final_is_not_kept(owner, fake, site):  # noqa: F811
    gone = (f"{AU}for-an-hour", "a", "aus", 1, 10, 2.0)
    addresses = SearchAddress.objects.order_by("address").values_list("address", flat=True)
    fake.rows[AU][D2] = [ROW, gone]
    fetch(owner, site)
    assert list(addresses.all()) == [gone[0], ROW[0]]
    # Not in the next copy.
    fake.rows[AU][D2] = [ROW]
    next_look()
    assert list(addresses.all()) == [ROW[0]]
    # Not in the final figures.
    fake.rows[AU][D2] = [ROW, gone]
    next_look()
    assert len(addresses.all()) == 2
    fake.rows[AU][D2] = [ROW]
    final_by(fake, D2)
    next_look()
    assert list(addresses.all()) == [ROW[0]]
    # Never followed by any.
    fake.rows[AU][D3] = [gone]
    next_look()
    assert len(addresses.all()) == 2
    ProvisionalPage.objects.update(read=timezone.now() - properties.STALE - timedelta(minutes=1))
    provisional.expire()
    assert list(addresses.all()) == [ROW[0]]


def test_a_day_with_a_final_total_is_not_provisional_while_its_pages_come(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    assert early(site).days == [D2, D3]
    fake.on_query = lambda b: (
        error("quotaExceeded") if b["dimensions"] != ["date"] and b["startDate"] == str(D2) else None
    )
    final_by(fake, D2)
    next_look()
    assert not SearchDay.objects.filter(day=D2).exists()
    assert early(site).days == [D3]


def test_a_day_google_leaves_out_of_the_final_ones_does_not_stay_provisional(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    del fake.rows[AU][D2]
    final_by(fake, D3)
    fake.on_query = lambda b: error("backendError", 503) if b["dataState"] == "all" else None
    next_look()
    assert not ProvisionalDay.objects.exists() and not ProvisionalPage.objects.exists()


def test_the_window_is_told_when_more_is_about_to_come(owner, fake, site):  # noqa: F811
    send(owner, "post", path(site, "/import"), {"months": 1})
    while Property.objects.get().status != "done":
        assert jobs.run_next((properties.IMPORT_JOB,))
    assert owner.get(path(site)).json()["refreshing"] is True
    work()
    assert owner.get(path(site)).json()["refreshing"] is False


def test_only_the_copies_counted_say_what_is_still_changing(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {d: [ROW, SHOP] for d in (D1, D2)})
    fake.add(AU, {d: [ROW] for d in (D1, D2)})
    final_by(fake, D1)
    site = site_for(owner, AU)
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    ProvisionalDay.objects.update(changing=False)
    ProvisionalDay.objects.filter(property__site_url=DOMAIN).update(changing=True)
    assert (early(site).days, early(site).changing) == ([D2], [])
    ProvisionalDay.objects.update(changing=True)
    assert early(site).changing == [D2]


def test_a_day_google_cut_short_says_so_when_counted_by_page(owner, fake, monkeypatch):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {d: [ROW, SHOP] for d in (D1, D2)})
    final_by(fake, D1)
    site = site_for(owner, AU)
    use(owner, site, DOMAIN)
    whole = console.day_rows
    monkeypatch.setattr(console, "day_rows", lambda *a, **k: (whole(*a, **k)[0], True))
    fetch(owner, site)
    found = early(site)
    assert (found.counted, found.capped) == (Counted.PAGE, [D2])
    assert (
        figures.provisional_totals(Workspace.objects.get(), Property.objects.get().id, Source.WEB).capped
        == []
    )


def test_old_copies_are_neither_shown_nor_kept(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    WorkspaceConnection.objects.all().delete()
    provisional.expire()
    assert early(site).days == [D2, D3]
    for model in (ProvisionalDay, ProvisionalPage):
        model.objects.update(read=timezone.now() - properties.STALE - timedelta(minutes=1))
    assert early(site).days == []
    assert owner.get(path(site)).json()["properties"][0]["provisional"] is None
    provisional.expire()
    assert not ProvisionalDay.objects.exists() and not ProvisionalPage.objects.exists()
    assert provisional.expire in jobs.HOUSEKEEPING


def test_overlapping_properties_count_an_address_once_and_final_wins(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {d: [ROW, SHOP] for d in (D1, D2)})
    fake.add(AU, {d: [ROW] for d in (D1, D2)})
    final_by(fake, D1)
    site = site_for(owner, AU)
    use(owner, site, DOMAIN)
    fetch(owner, site)
    # The domain's total has the shop in it, so the site is counted by page.
    found = early(site)
    assert (found.counted, found.days, sums(found.rows)) == (Counted.PAGE, [D2], (1, 10))
    use(owner, site, DOMAIN, AU)
    fetch(owner, site)
    found = early(site)
    assert (found.counted, sums(found.rows)) == (Counted.PROPERTY, (1, 10))
    # Final in either of them, the day is no longer provisional for what that one holds.
    for url in (AU, DOMAIN):
        prop = Property.objects.get(site_url=url)
        day = SearchDay.objects.create(
            workspace=prop.workspace, property=prop, day=D2, imported=timezone.now()
        )
        assert early(site).days == [], url
        # Nor by a total whose pages Google has none of yet.
        pages = ProvisionalPage.objects.all()
        kept = list(pages)
        pages.delete()
        assert early(site).days == [], url
        ProvisionalPage.objects.bulk_create(kept)
        day.delete()
    # A narrower one final for the day takes it out of a wider one's total as well.
    section = Property.objects.create(
        workspace=prop.workspace, site_url=f"{AU}guide", level="workspace", first_asked_at=timezone.now()
    )
    link = SiteProperty.objects.create(workspace=prop.workspace, site_id=site, property=section)
    SearchDay.objects.create(workspace=prop.workspace, property=section, day=D2, imported=timezone.now())
    assert early(site).days == []
    link.delete()
    section.delete()
    ProvisionalDay.objects.filter(property__site_url=AU).delete()
    found = early(site)
    assert (found.counted, sums(found.rows)) == (Counted.PAGE, (1, 10))


def test_it_goes_with_the_property(owner, fake, site):  # noqa: F811
    fetch(owner, site)
    use(owner, site)
    erase(owner)
    work()
    assert not Property.objects.exists() and not ProvisionalPage.objects.exists()
