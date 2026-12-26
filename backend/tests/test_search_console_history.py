"""What was imported from Search Console is only ever deleted on purpose: docs/decisions/0086.
Every address, query and number here is made up, and Google is the stand-in of
`test_search_console`."""

import io
import zipfile
from datetime import date, timedelta

import pytest
from django.db.models import Sum
from django.utils import timezone

from accounts.models import Membership, Organisation, Workspace
from briefs import jobs, schedules
from briefs.models import Job, Schedule
from googledata import connections, figures, importing, properties, upkeep
from googledata.models import (
    SOURCE_FIGURES,
    PageDay,
    Property,
    QueryDay,
    SearchAddress,
    SearchDay,
    SearchGap,
    SearchPart,
    SearchQuery,
    SiteProperty,
    WorkspaceConnection,
)
from workspaces import archive

from .helpers import send
from .test_google_connection import connect
from .test_google_connection import disconnect as end_connection
from .test_search_console import (  # noqa: F401 - `fake` is a fixture
    AU,
    DOMAIN,
    WWW,
    error,
    fake,
    path,
    site_for,
    use,
)
from .test_search_console_automatic import someone

pytestmark = pytest.mark.django_db(transaction=True)

D1, D2, D3 = (date.today() - timedelta(days=n) for n in (6, 5, 4))
ROW = (f"{WWW}guide", "a", "aus", 1, 2, 1.0)
KINDS = (properties.IMPORT_JOB, properties.REMOVE_JOB, properties.CHECK_JOB)


def work() -> None:
    while jobs.run_next(KINDS):
        pass


def fetch(client, site: str) -> dict:
    assert send(client, "post", path(site, "/import"), {"months": 1}).status_code == 200
    work()
    return look(client, site)


def look(client, site: str) -> dict:
    return client.get(path(site)).json()["properties"][0]


def next_look() -> None:
    Job.objects.filter(status="queued").update(run_after=timezone.now())
    Schedule.objects.update(due=timezone.now() - timedelta(minutes=1))
    schedules.tick()
    work()


def kept(client) -> list[dict]:
    answer = client.get("/api/search-console/kept")
    assert answer.status_code == 200, answer.content
    return answer.json()


def erase(client, row: dict, status: int = 200, **other):
    said = {**{k: row[k] for k in ("name", "days", "first", "last", "parts")}, **other}
    answer = send(client, "post", f"/api/search-console/kept/{row['id']}/delete", said)
    assert answer.status_code == status, answer.content
    return answer.json()


def exported(ws: Workspace) -> bytes:
    out = io.BytesIO()
    archive.write(ws, out, timezone.now())
    with zipfile.ZipFile(out) as zipped:
        files = [n for n in zipped.namelist() if "/search-" in n or n.endswith("/schedules.json")]
        return b"".join(zipped.read(name) for name in files)


def clicks(site: str) -> int:
    ws = Workspace.objects.get()
    return figures.page_days(ws, site).aggregate(n=Sum("clicks"))["n"] or 0


def message(client) -> str:
    return client.get("/api/search-console/warnings").json()[0]["message"]


@pytest.fixture
def site(owner, fake) -> str:  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {D1: [ROW], D2: [ROW]})
    fake.more[WWW, "image", False] = {D3: [ROW]}
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    return site


# --- losing the connection ---------------------------------------------------------------


def disconnect(owner, fake):  # noqa: F811
    assert end_connection(owner).status_code == 200


def withdraw(owner, fake):  # noqa: F811
    fake.live.clear()


def lose_access(owner, fake):  # noqa: F811
    fake.on_query = lambda b: error("forbidden")


@pytest.mark.parametrize(
    ("lose", "said"),
    [
        (disconnect, upkeep.NOT_CONNECTED),
        (withdraw, upkeep.RECONNECT),
        (lose_access, importing.NO_ACCESS),
    ],
)
def test_losing_the_connection_keeps_every_figure_and_another_account_carries_on(
    owner,
    fake,  # noqa: F811
    site,
    lose,
    said,  # noqa: F811
):
    held = Property.objects.get().id
    before = set(PageDay.objects.values_list("id", flat=True))
    lose(owner, fake)
    fake.rows[WWW][D3] = [ROW]
    next_look()
    assert message(owner) == said
    assert set(PageDay.objects.values_list("id", flat=True)) == before and clicks(site) == 2
    assert look(owner, site)["days"] == 2 and kept(owner) == []
    assert not Job.objects.filter(kind=properties.REMOVE_JOB).exists()
    # Someone else's account that can read it: the same history, and what was missed comes in.
    fake.on_query = lambda b: None
    connect(owner, fake)
    next_look()
    assert owner.get("/api/search-console/warnings").json() == []
    assert Property.objects.get().id == held and clicks(site) == 3
    assert before < set(PageDay.objects.values_list("id", flat=True))


def test_an_account_connected_at_the_other_level_carries_on_too(owner, fake, site):  # noqa: F811
    disconnect(owner, fake)
    fake.rows[WWW][D3] = [ROW]
    connect(owner, fake, level="organisation")
    next_look()
    assert owner.get("/api/search-console/warnings").json() == [] and clicks(site) == 3
    # The one it was chosen with comes first again once it is back.
    connect(owner, fake)
    ws = Workspace.objects.get()
    assert connections.reader("workspace", ws) == WorkspaceConnection.objects.get()


@pytest.mark.parametrize("gone", [True, False])
def test_the_person_who_connected_leaving_or_losing_their_role_changes_nothing(
    owner,
    fake,  # noqa: F811
    site,
    gone,  # noqa: F811
):
    admin = someone("admin@example.com", "admin")
    connect(admin, fake)
    theirs = Membership.objects.filter(user__email="admin@example.com")
    if gone:
        assert send(owner, "delete", f"/api/people/{theirs.get().user_id}").status_code in (200, 204)
    else:
        theirs.update(role="member")
    fake.rows[WWW][D3] = [ROW]
    next_look()
    assert clicks(site) == 3 and owner.get("/api/search-console/warnings").json() == []


# --- taking a property off its last site ---------------------------------------------------


def test_taking_a_property_off_its_last_site_keeps_its_history(owner, fake, site):  # noqa: F811
    before = PageDay.objects.count()
    use(owner, site)
    work()
    assert not SiteProperty.objects.exists() and PageDay.objects.count() == before == 2
    row = Property.objects.get()
    # Every day of any kind, not only those of web search.
    assert kept(owner) == [
        {
            "id": str(row.id),
            "site_url": WWW,
            "name": WWW,
            "deleting": False,
            "days": 3,
            "first": str(D1),
            "last": str(D3),
            "parts": SearchDay.objects.count() + SearchPart.objects.count(),
        }
    ]
    # Nothing more is asked for it.
    fake.asked.clear()
    next_look()
    assert not fake.asked and clicks(site) == 0


def test_deleting_the_last_site_keeps_it_too(owner, fake, site):  # noqa: F811
    other = site_for(owner, AU, name="AU")
    use(owner, other, WWW)
    assert send(owner, "delete", f"/api/sites/{site}").status_code == 204
    assert kept(owner) == []
    assert send(owner, "delete", f"/api/sites/{other}").status_code == 204
    work()
    assert [k["days"] for k in kept(owner)] == [3] and PageDay.objects.count() == 2


def test_a_site_takes_up_what_was_kept_even_with_google_away(owner, fake, site):  # noqa: F811
    held = Property.objects.get().id
    use(owner, site)
    work()
    disconnect(owner, fake)
    other = site_for(owner, name="Other")
    assert owner.get(path(other)).json()["kept"] is True
    offered = owner.get(path(other, "/available")).json()["properties"]
    assert [(p["site_url"], p["history"]["days"], p["covers"]) for p in offered] == [(WWW, 3, True)]
    use(owner, other, WWW)
    assert Property.objects.get().id == held and clicks(other) == 2 and kept(owner) == []
    # Once Google is back, what was missed comes in by itself, as it did before.
    fake.rows[WWW][D3] = [ROW]
    connect(owner, fake)
    next_look()
    assert clicks(other) == 3


def test_one_google_offers_says_what_is_kept_and_a_new_one_is_still_checked(owner, fake, site):  # noqa: F811
    use(owner, site)
    fake.add(DOMAIN, {})
    offered = owner.get(path(site, "/available")).json()["properties"]
    assert {p["site_url"]: p["history"] and p["history"]["days"] for p in offered} == {WWW: 3, DOMAIN: None}
    use(owner, site, WWW, "https://elsewhere.example/", status=400)
    assert not SiteProperty.objects.exists()


def test_one_with_nothing_in_it_just_goes(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(WWW, {})
    site = site_for(owner)
    use(owner, site, WWW)
    use(owner, site)
    assert kept(owner) == []
    # Chosen again before the job got to it, it stays.
    use(owner, site, WWW)
    work()
    assert SiteProperty.objects.count() == Property.objects.filter(deleting=None).count() == 1
    use(owner, site)
    work()
    assert not Property.objects.exists()


# --- deleting on purpose -------------------------------------------------------------------


def test_history_is_deleted_at_once_for_someone_who_typed_its_name(owner, fake, site):  # noqa: F811
    use(owner, site)
    [row] = kept(owner)
    assert erase(owner, row, name=f" {WWW} ")[0]["deleting"] is True
    # On its way out, it can't be taken up again, nor is it offered as kept.
    use(owner, site, WWW, status=409)
    assert owner.get(path(site)).json()["kept"] is False
    work()
    assert kept(owner) == []
    for model in (*SOURCE_FIGURES, PageDay, QueryDay, SearchDay, SearchPart, SearchAddress, SearchQuery):
        assert not model.objects.exists(), model
    assert not Property.objects.exists() and not Schedule.objects.exists()
    use(owner, site, WWW)
    assert look(owner, site)["history"] is None


def test_one_deleted_can_be_chosen_again_only_once_all_of_it_is_gone(owner, fake, site):  # noqa: F811
    use(owner, site)
    before = Property.objects.get().id
    erase(owner, kept(owner)[0])
    # The job got as far as the figures and has the addresses still to do.
    for model in (PageDay, QueryDay, *SOURCE_FIGURES, SearchDay, SearchPart):
        model.objects.all().delete()
    assert SearchAddress.objects.exists()
    use(owner, site, WWW, status=409)
    work()
    use(owner, site, WWW)
    assert Property.objects.get().id != before


def test_an_export_started_after_that_has_none_of_it(owner, fake, site):  # noqa: F811
    ws = Workspace.objects.get()
    held = str(Property.objects.get().id).encode()
    use(owner, site)
    assert held in exported(ws)
    erase(owner, kept(owner)[0])
    # Before the job has deleted anything.
    assert PageDay.objects.exists() and held not in exported(ws)


def test_what_one_account_was_refused_does_not_hold_back_an_older_one(owner, fake):  # noqa: F811
    connect(owner, fake, level="organisation")
    connect(owner, fake)
    fake.add(WWW, {D1: [ROW]})
    fake.more[WWW, "image", False] = {D1: [ROW]}
    site = site_for(owner)
    use(owner, site, WWW)
    fake.on_query = lambda b: error("forbidden") if b["type"] == "image" else None
    fetch(owner, site)
    assert SearchGap.objects.filter(source="image", until__gt=timezone.now()).exists()
    fake.on_query = lambda b: None
    # Another account's grant, which Google doesn't end with this one.
    WorkspaceConnection.objects.all().delete()
    next_look()
    assert SearchPart.objects.filter(source="image", kind="page").exists()


def test_a_domain_is_typed_as_people_know_it(owner, fake):  # noqa: F811
    connect(owner, fake)
    fake.add(DOMAIN, {D1: [ROW]})
    site = site_for(owner)
    use(owner, site, DOMAIN)
    fetch(owner, site)
    use(owner, site)
    [row] = kept(owner)
    assert row["name"] == "example.com"
    erase(owner, row, name=DOMAIN, status=400)
    erase(owner, row)
    work()
    assert not Property.objects.exists()


def test_nothing_is_deleted_without_the_name_or_beyond_what_was_shown(owner, fake, site):  # noqa: F811
    use(owner, site)
    [row] = kept(owner)
    for other in ("", "https://www.example.com", WWW.upper()):
        erase(owner, row, name=other, status=400)
    for changed in ({"days": 2}, {"first": str(D2)}, {"last": str(D2)}):
        erase(owner, row, **changed, status=409)
    # A site took it up, brought more in and let it go again, all since the list was shown.
    use(owner, site, WWW)
    erase(owner, row, status=409)
    fake.rows[WWW][D3 + timedelta(days=1)] = [ROW]
    fetch(owner, site)
    use(owner, site)
    erase(owner, row, status=409)
    # The same days, with more in one of them.
    [row] = kept(owner)
    ws = Workspace.objects.get()
    held = Property.objects.get()
    SearchPart.objects.create(
        workspace=ws, property=held, source="image", kind="page", day=D1, imported=timezone.now()
    )
    assert {**kept(owner)[0], "parts": 0} == {**row, "parts": 0}
    erase(owner, row, status=409)
    work()
    assert PageDay.objects.count() == 3 and [k["days"] for k in kept(owner)] == [4]


def test_only_who_manages_the_workspace_sees_or_deletes_it(owner, fake, site):  # noqa: F811
    use(owner, site)
    [row] = kept(owner)
    member = someone("member@example.com", "member")
    org = Organisation.objects.create(name="Other")
    Workspace.objects.create(name="Other", organisation=org)
    outsider = someone("other@example.com", "owner", org)
    for client, status in ((member, 403), (outsider, 404)):
        erase(client, row, status=status)
    assert outsider.get("/api/search-console/kept").json() == []
    work()
    assert PageDay.objects.count() == 2


def test_a_removal_left_over_from_before_deletes_nothing(owner, fake, site):  # noqa: F811
    ws = Workspace.objects.get()
    use(owner, site)
    jobs.enqueue(ws, properties.REMOVE_JOB, {"property_id": str(Property.objects.get().id)})
    work()
    assert PageDay.objects.count() == 2 and len(kept(owner)) == 1
