"""One Google account taking over from another: docs/decisions/0140. Each account here sees only
its own properties, and its grant ends by itself."""

import httpx
import pytest

from accounts.models import Workspace
from googledata import connections, console, google, importing, properties, upkeep
from googledata.models import PageDay, Property, WorkspaceConnection

from .helpers import send
from .test_google_accounts import ADA, SAM, as_, forget_who
from .test_google_connection import accounts, connect, disconnect, outcome, start
from .test_search_console import AU, D1, D2, D3, WWW, FakeConsole, error, fetch, site_for, use
from .test_search_console_automatic import next_look

pytestmark = pytest.mark.django_db(transaction=True)

BO = {"sub": "3003", "email": "bo@agency.example"}
ROW = (WWW, "a", "aus", 1, 2, 1.0)


class Accounts(FakeConsole):
    def __init__(self) -> None:
        super().__init__()
        self.owner_of: dict[str, str] = {}  # refresh token -> account
        self.can: dict[str, set[str]] = {}  # account -> the properties it can read
        self.read_by: list[str] = []

    def answer(self, transport, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == google.TOKEN_URL:
            response = super().answer(transport, request)
            body = response.json() if response.status_code == 200 else {}
            sent = self.calls[-1][1]
            if "refresh_token" in body:
                self.owner_of[body["refresh_token"]] = connections.google._account(self.id_token)[0]
            elif body:
                who = self.owner_of[sent["refresh_token"]]
                return httpx.Response(200, json={**body, "access_token": f"ya29.{who}"})
            return response
        if not url.startswith(console.BASE):
            return super().answer(transport, request)
        who = request.headers["authorization"].removeprefix("Bearer ya29.")
        if who not in {self.owner_of[t] for t in self.live}:
            return httpx.Response(401, json={"error": {"code": 401}})
        mine = self.can.get(who, set())
        if url != console.BASE:
            self.read_by.append(who)
            site_url = httpx.URL(url).path.removeprefix("/webmasters/v3/sites/")
            if not any(site_url.startswith(m) for m in mine):
                return error("forbidden")
        request.headers["authorization"] = "Bearer ya29.sentinel"
        every, self.sites = self.sites, [s for s in self.sites if s["siteUrl"] in mine]
        try:
            return super().answer(transport, request)
        finally:
            self.sites = every

    def end(self, who: dict) -> None:
        self.live = {t: s for t, s in self.live.items() if self.owner_of[t] != who["sub"]}


@pytest.fixture
def fake(monkeypatch, settings) -> Accounts:
    settings.GOOGLE_CLIENT_ID = "client-id.apps.googleusercontent.com"
    settings.GOOGLE_CLIENT_SECRET = "client-secret-sentinel-0123456789"
    settings.CSRF_TRUSTED_ORIGINS = []
    found = Accounts()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda t, r: found.answer(t, r))
    monkeypatch.setattr(console.time, "sleep", lambda s: None)
    return found


def join(owner, fake, who: dict, *site_urls: str, level: str = "workspace") -> None:
    as_(fake, who)
    fake.can[who["sub"]] = set(site_urls)
    connect(owner, fake, level)


def of(who: dict) -> WorkspaceConnection:
    return WorkspaceConnection.objects.get(subject=who["sub"])


def named(owner, who: dict) -> dict:
    return next(a for a in accounts(owner) if a["email"] == who["email"])


@pytest.fixture
def site(owner, fake) -> str:
    """Read through Sam's account, with Ada's able to read it too."""
    join(owner, fake, SAM, WWW)
    fake.add(WWW, {D1: [ROW], D2: [ROW]})
    site = site_for(owner)
    use(owner, site, WWW)
    fetch(owner, site)
    join(owner, fake, ADA, WWW)
    fake.rows[WWW][D3] = [ROW]
    fake.read_by.clear()
    assert Property.objects.get().account == of(SAM).id
    return site


def withdrawn(owner, fake) -> None:
    fake.end(SAM)


def disconnected(owner, fake) -> None:
    assert disconnect(owner, account=named(owner, SAM)).json()["ended"] == "ended"
    # Sam's grant ended at Google, and nobody else's.
    fake.live = {t: fake.scope for t, who in fake.owner_of.items() if who != SAM["sub"]}


def shut_out(owner, fake) -> None:
    fake.can[SAM["sub"]] = set()


@pytest.mark.parametrize("lose", [withdrawn, disconnected, shut_out])
def test_another_account_takes_over(owner, fake, site, lose):
    held = Property.objects.get().id
    before = set(PageDay.objects.values_list("id", flat=True))
    lose(owner, fake)
    next_look()
    row = Property.objects.get()
    assert (row.id, row.status, row.error, row.account) == (held, "done", "", of(ADA).id)
    assert before < set(PageDay.objects.values_list("id", flat=True))
    assert PageDay.objects.filter(day=D3).count() == 1
    assert owner.get("/api/search-console/warnings").json() == []


def test_an_account_that_works_again_takes_nothing_back(owner, fake, site):
    shut_out(owner, fake)
    next_look()
    fake.can[SAM["sub"]] = {WWW}
    fake.read_by.clear()
    next_look()
    assert set(fake.read_by) == {ADA["sub"]} and Property.objects.get().account == of(ADA).id


def test_the_workspaces_own_are_tried_first_then_the_longest_connected(owner, fake, site):
    join(owner, fake, BO, WWW, level="organisation")
    ws = Workspace.objects.get()
    assert [r.subject for r in connections.accounts("search_console", ws)] == ["1001", "2002", "3003"]
    for who in (SAM, ADA):
        fake.can[who["sub"]] = set()
    next_look()
    row = Property.objects.get()
    assert (row.status, row.level) == ("done", "organisation")
    assert list(dict.fromkeys(fake.read_by)) == ["1001", "2002", "3003"]


def test_only_the_property_an_account_lost_moves(owner, fake, site):
    fake.can[SAM["sub"]] = {WWW, AU}
    fake.add(AU, {D1: [ROW]})
    other = site_for(owner, AU, name="AU")
    use(owner, other, AU)
    fetch(owner, other)
    assert Property.objects.get(site_url=AU).account == of(SAM).id
    fake.can[SAM["sub"]] = {AU}
    next_look()
    assert Property.objects.get(site_url=WWW).account == of(ADA).id
    assert Property.objects.get(site_url=AU).account == of(SAM).id


def test_google_away_or_out_of_quota_moves_nothing(owner, fake, site):
    fake.on_query = lambda b: error("quotaExceeded")
    next_look()
    row = Property.objects.get()
    assert (row.status, row.account) == ("waiting", of(SAM).id) and set(fake.read_by) == {"1001"}


def test_refused_install_keys_move_nothing(owner, fake, site):
    fake.error = "invalid_client"
    next_look()
    row = Property.objects.get()
    assert (row.error, row.account) == (importing.KEYS, of(SAM).id) and not fake.read_by


def test_one_kind_an_account_is_refused_moves_nothing(owner, fake, site):
    fake.on_query = lambda b: error("forbidden") if b["type"] == "image" else None
    next_look()
    row = Property.objects.get()
    assert (row.status, row.account) == ("done", of(SAM).id) and set(fake.read_by) == {"1001"}


def test_with_nobody_left_it_waits_and_picks_up_with_the_next_account(owner, fake, site):
    before = PageDay.objects.count()
    fake.can[SAM["sub"]] = fake.can[ADA["sub"]] = set()
    next_look()
    row = Property.objects.get()
    assert (row.status, row.error, row.account) == ("failed", importing.NO_ACCESS, of(SAM).id)
    assert PageDay.objects.count() == before
    [said] = owner.get("/api/search-console/warnings").json()
    assert said["message"] == importing.NO_ACCESS and said["next_due"]
    join(owner, fake, BO, WWW)
    next_look()
    row.refresh_from_db()
    assert (row.status, row.account) == ("done", of(BO).id) and PageDay.objects.filter(day=D3).exists()
    assert owner.get("/api/search-console/warnings").json() == []


def test_every_account_withdrawn_asks_to_reconnect(owner, fake, site):
    fake.end(SAM)
    fake.end(ADA)
    next_look()
    assert Property.objects.get().error == importing.WITHDRAWN
    assert [w["message"] for w in owner.get("/api/search-console/warnings").json()] == [upkeep.RECONNECT]


def test_a_day_is_never_read_by_two_accounts(owner, fake, monkeypatch):
    monkeypatch.setattr(console, "PAGE_ROWS", 2)
    monkeypatch.setattr(console, "DAY_ROWS", 4)
    join(owner, fake, SAM, WWW)
    join(owner, fake, ADA, WWW)
    fake.add(WWW, {D1: [(f"{WWW}{n}", "a", "aus", 1, 2, 1.0) for n in range(3)]})
    site = site_for(owner)
    use(owner, site, WWW)
    pages = []

    def answer(body):
        if body["dimensions"] == ["page"] and body["dataState"] == "final" and body["type"] == "web":
            pages.append((fake.read_by[-1], body["startRow"]))
            if len(pages) == 1:
                fake.can["1001"] = set()

    fake.on_query = answer
    assert fetch(owner, site)["properties"][0]["status"] == "done"
    assert pages == [("1001", 0), ("2002", 0), ("2002", 2)] and PageDay.objects.count() == 3


def test_one_from_before_accounts_were_remembered_goes_by_its_level(owner, fake, site):
    join(owner, fake, BO, WWW, level="organisation")
    Property.objects.update(level="organisation", account=None)
    next_look()
    assert set(fake.read_by) == {"3003"}
    assert Property.objects.get().level == "organisation" and Property.objects.get().account is not None
    assert Property.objects.get().status == properties.Status.DONE


# --- choosing, and what a disconnect would do -----------------------------------------------


def about(owner, who: dict) -> dict:
    return owner.get(f"/api/google/accounts/{named(owner, who)['id']}/after").json()


def test_each_property_is_listed_once_and_one_account_failing_hides_only_its_own(owner, fake):
    join(owner, fake, SAM, WWW)
    join(owner, fake, ADA, WWW, AU)
    fake.add(WWW, {D1: [ROW]})
    fake.add(AU, {D1: [ROW]})
    found = owner.get("/api/search-console/properties").json()
    assert [p["site_url"] for p in found["properties"]] == [WWW, AU] and found["problems"] == []
    fake.end(SAM)
    found = owner.get("/api/search-console/properties").json()
    assert [p["site_url"] for p in found["properties"]] == [WWW, AU]
    assert found["problems"] == [{"email": "sam@agency.example", "problem": "reconnect"}]
    site = site_for(owner)
    use(owner, site, WWW, AU)
    assert set(Property.objects.values_list("account", flat=True)) == {of(ADA).id}


def test_a_new_site_is_described_by_whichever_account_can_read_it(owner, fake):
    join(owner, fake, SAM, AU)
    join(owner, fake, ADA, WWW)
    fake.add(WWW, {D1: [ROW]})
    said = send(owner, "post", "/api/search-console/about", {"site_url": WWW}).json()
    assert said["country"] == "AU"


def test_before_a_disconnect_it_says_who_takes_over(owner, fake, site):
    assert about(owner, SAM) == {
        "stays": False,
        "properties": [{"name": WWW, "taken_by": "ada@client.example", "sure": True}],
    }
    assert about(owner, ADA) == {"stays": False, "properties": []}
    fake.can[ADA["sub"]] = set()
    assert about(owner, SAM)["properties"] == [{"name": WWW, "taken_by": None, "sure": True}]
    connect(owner, fake, product="analytics")
    assert about(owner, ADA)["stays"] is True


def test_an_account_that_cannot_be_asked_may_take_over(owner, fake, site, monkeypatch):
    def away(token):
        raise google.Unreachable

    monkeypatch.setattr(console, "properties", away)
    expected = [{"name": WWW, "taken_by": "ada@client.example", "sure": False}]
    assert about(owner, SAM)["properties"] == expected


def test_nothing_is_said_about_an_account_of_another_workspace(owner, fake, site):
    theirs = named(owner, SAM)["id"]
    second = Workspace.objects.create(organisation=Workspace.objects.get().organisation, name="Second")
    send(owner, "post", "/api/session/workspace", {"workspace": str(second.id)})
    assert owner.get(f"/api/google/accounts/{theirs}/after").status_code == 404


@pytest.mark.parametrize("what", ["API off", "no answer"])
def test_trouble_that_is_the_same_for_every_account_moves_nothing(owner, fake, site, what):
    fake.on_query = lambda b: error("accessNotConfigured") if what == "API off" else httpx.Response(503)
    next_look()
    assert Property.objects.get().account == of(SAM).id and set(fake.read_by) == {"1001"}


def test_a_withdrawn_account_still_answers_for_what_nobody_else_can_read(owner, fake, site):
    fake.can[ADA["sub"]] = set()
    fake.end(SAM)
    send(owner, "post", "/api/google/check", {})
    assert about(owner, SAM)["properties"] == [{"name": WWW, "taken_by": None, "sure": True}]
    assert about(owner, ADA)["properties"] == []


def test_losing_the_last_account_part_way_never_says_google_is_not_connected(owner, fake, site):
    fake.can[SAM["sub"]] = set()

    def answer(body):
        if fake.read_by[-1] == ADA["sub"]:
            WorkspaceConnection.objects.filter(subject=ADA["sub"]).delete()

    fake.on_query = answer
    next_look()
    assert Property.objects.get().error == importing.NO_ACCESS


@pytest.mark.parametrize("checked", [True, False])
@pytest.mark.parametrize("lose", [withdrawn, shut_out])
def test_the_only_account_left_that_works_is_said_to_be_needed(owner, fake, site, lose, checked):
    """Before an import has moved the property to it."""
    lose(owner, fake)
    if checked:
        send(owner, "post", "/api/google/check", {})
    assert Property.objects.get().account == of(SAM).id
    assert about(owner, ADA)["properties"] == [{"name": WWW, "taken_by": None, "sure": True}]


def unanswered(monkeypatch, *people: dict) -> None:
    """Google gives no answer about what these accounts can read."""
    real = console.properties

    def properties(token):
        if token.removeprefix("ya29.") in {who["sub"] for who in people}:
            raise google.Unreachable
        return real(token)

    monkeypatch.setattr(console, "properties", properties)


def test_the_only_one_known_to_read_it_is_needed_when_an_earlier_one_cannot_be_asked(
    owner, fake, site, monkeypatch
):
    join(owner, fake, BO, WWW)
    withdrawn(owner, fake)
    unanswered(monkeypatch, ADA)
    assert about(owner, BO)["properties"] == [{"name": WWW, "taken_by": "ada@client.example", "sure": False}]
    assert about(owner, ADA)["properties"] == [{"name": WWW, "taken_by": "bo@agency.example", "sure": True}]


def test_one_that_could_be_needed_is_told_when_the_last_reader_cannot_be_asked(
    owner, fake, site, monkeypatch
):
    join(owner, fake, BO, WWW)
    unanswered(monkeypatch, SAM)
    # Sam's is still tried before Bo's, which is why it isn't said that Bo's will.
    assert about(owner, ADA)["properties"] == [{"name": WWW, "taken_by": "sam@agency.example", "sure": False}]
    # Ada's is known to read it and comes first, so nothing waits for Bo's.
    assert about(owner, BO)["properties"] == []


def test_a_dead_account_tried_last_does_not_hide_that_access_was_lost(owner, fake, site):
    fake.end(ADA)
    send(owner, "post", "/api/google/check", {})
    shut_out(owner, fake)
    next_look()
    assert Property.objects.get().error == importing.NO_ACCESS


def reconnect(owner, fake, row, who: dict) -> str:
    shown = next(a for a in accounts(owner) if a["id"] == str(row.id))
    as_(fake, who)
    return outcome(owner.get(fake.allow(start(owner, account=shown))))


@pytest.mark.parametrize("listed", [True, False])
def test_an_unnamed_account_is_never_replaced_by_one_that_reads_less(owner, fake, listed):
    join(owner, fake, SAM, WWW, AU)
    if listed:
        join(owner, fake, ADA, AU)
    fake.can[ADA["sub"]] = {AU}
    fake.add(WWW, {})
    fake.add(AU, {})
    sam = of(SAM)
    forget_who(sam)
    assert reconnect(owner, fake, sam, ADA) == "another"
    kept = WorkspaceConnection.objects.get(id=sam.id)
    assert (kept.subject, kept.token_sealed) == ("", sam.token_sealed)
    assert WorkspaceConnection.objects.count() == 2
    # The one it is fills it in all the same.
    assert reconnect(owner, fake, sam, SAM) == "connected"
    assert of(SAM).id == sam.id


def test_an_unnamed_account_that_no_longer_works_is_replaced(owner, fake):
    join(owner, fake, SAM, WWW)
    sam = of(SAM)
    forget_who(sam)
    fake.end(SAM)
    fake.can[ADA["sub"]] = set()
    assert reconnect(owner, fake, sam, ADA) == "connected"
    assert of(ADA).id == sam.id and WorkspaceConnection.objects.count() == 1


def test_an_unnamed_account_that_cannot_be_asked_is_left_as_it_was(owner, fake, monkeypatch):
    join(owner, fake, SAM, WWW)
    sam = of(SAM)
    forget_who(sam)

    def away(token):
        raise google.Unreachable

    monkeypatch.setattr(console, "properties", away)
    assert reconnect(owner, fake, sam, SAM) == "another"
    assert WorkspaceConnection.objects.filter(id=sam.id, subject="").exists()
