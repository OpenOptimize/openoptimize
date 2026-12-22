"""Connecting Google to read Search Console: docs/decisions/0070. Google is a stand-in that
answers httpx's own transport, so everything up to the socket is the app's."""

import base64
import hashlib
import json
import logging
import threading
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from django.db import connection as database
from django.test import Client

from accounts.models import Membership, Organisation, User, Workspace
from briefs import linktokens
from config.redact import redact
from googledata import api as google_api
from googledata import connections, google
from googledata.models import OrganisationConnection, WorkspaceConnection
from publicapi.models import read_secret
from workspaces.delete import delete_workspace, lock

from .helpers import member_of, send

pytestmark = pytest.mark.django_db(transaction=True)

CLIENT_SECRET = "client-secret-sentinel-0123456789"
PASSWORD = "a long enough passphrase"


class FakeGoogle:
    """Google's token and revoke endpoints, with PKCE checked as Google does."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.codes: dict[str, str] = {}  # code -> challenge
        self.live: set[str] = set()
        self.scope = google.SCOPE
        self.down = False
        self.error: str | None = None
        self.refresh = True
        self.before_answer = lambda: None

    def allow(self, url: str, code: str = "code-sentinel-0123456789") -> str:
        """The person says yes on Google's screen: the address they are sent back to."""
        query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        self.codes[code] = query["code_challenge"]
        back = httpx.URL(query["redirect_uri"], params={"state": query["state"], "code": code})
        return f"{back.path}?{back.query.decode()}"

    def answer(self, _transport, request: httpx.Request) -> httpx.Response:
        if self.down:
            raise httpx.ConnectError("no route", request=request)
        data = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.calls.append((str(request.url), data))
        self.before_answer()
        if self.error:
            return httpx.Response(400, json={"error": self.error, "error_description": data.get("code", "")})
        if str(request.url) == google.REVOKE_URL:
            if data["token"] not in self.live:
                return httpx.Response(400, json={"error": "invalid_token"})
            self.live.clear()  # Google ends every grant the account gave this client.
            return httpx.Response(200, json={})
        assert str(request.url) == google.TOKEN_URL
        assert data["client_secret"] == CLIENT_SECRET
        if data["grant_type"] == "refresh_token":
            if data["refresh_token"] not in self.live:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "ya29.sentinel", "scope": google.SCOPE})
        challenge = self.codes.pop(data["code"], None)
        verifier = hashlib.sha256(data["code_verifier"].encode()).digest()
        if challenge != base64.urlsafe_b64encode(verifier).rstrip(b"=").decode():
            return httpx.Response(400, json={"error": "invalid_grant"})
        token = f"1//refresh-sentinel-{len(self.calls)}"
        self.live.add(token)
        body = {"access_token": "ya29.sentinel", "expires_in": 3599, "scope": self.scope}
        return httpx.Response(200, json={**body, **({"refresh_token": token} if self.refresh else {})})


@pytest.fixture
def fake(monkeypatch, settings) -> FakeGoogle:
    settings.GOOGLE_CLIENT_ID = "client-id.apps.googleusercontent.com"
    settings.GOOGLE_CLIENT_SECRET = CLIENT_SECRET
    settings.CSRF_TRUSTED_ORIGINS = []
    found = FakeGoogle()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda t, r: found.answer(t, r))
    return found


def start(client: Client, level: str = "workspace") -> str:
    response = send(client, "post", "/api/google/connect", {"level": level})
    assert response.status_code == 200, response.content
    return response.json()["url"]


def outcome(response) -> str:
    assert response.status_code == 302, response.content
    path, _, how = response["Location"].partition("?google=")
    assert path == "/settings/sites"
    assert response["Cache-Control"] == "no-store"
    return how


def connect(client: Client, fake: FakeGoogle, level: str = "workspace") -> None:
    assert outcome(client.get(fake.allow(start(client, level)))) == "connected"


def test_without_keys_nothing_can_be_connected(owner, settings):
    settings.CSRF_TRUSTED_ORIGINS = []
    status = owner.get("/api/google").json()
    assert status["configured"] is False and status["workspace"] is None
    assert status["redirect_uri"] == "http://testserver/api/google/callback"
    assert send(owner, "post", "/api/google/connect", {"level": "workspace"}).status_code == 409


def test_it_asks_for_read_only_search_console_with_pkce_and_nothing_else(owner, fake):
    url = start(owner)
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert query["scope"] == "https://www.googleapis.com/auth/webmasters.readonly"
    assert (query["access_type"], query["prompt"]) == ("offline", "consent")
    assert query["code_challenge_method"] == "S256" and len(query["code_challenge"]) == 43
    assert "include_granted_scopes" not in query
    pending = owner.session[google_api.PENDING]
    assert pending["verifier"] not in url and CLIENT_SECRET not in url


@pytest.mark.parametrize(
    ("level", "model"), [("workspace", WorkspaceConnection), ("organisation", OrganisationConnection)]
)
def test_an_owner_connects_and_disconnects(owner, fake, level, model):
    connect(owner, fake, level)
    row = model.objects.get()
    status = owner.get("/api/google").json()
    assert status[level]["connected_by"] == "Sam" and status[level]["problem"] == ""
    assert (WorkspaceConnection.objects.count() + OrganisationConnection.objects.count()) == 1
    assert connections.access_token(row, Workspace.objects.get()) == "ya29.sentinel"

    gone = send(owner, "post", "/api/google/disconnect", {"level": level}).json()
    assert gone["revoked"] is True and gone[level] is None
    assert not model.objects.exists() and fake.calls[-1][0] == google.REVOKE_URL
    # Again is fine, and asks Google nothing.
    calls = len(fake.calls)
    assert send(owner, "post", "/api/google/disconnect", {"level": level}).json()["revoked"] is True
    assert len(fake.calls) == calls


def test_a_state_works_once_and_a_wrong_one_cancels_nothing(owner, fake):
    back = fake.allow(start(owner))
    assert outcome(owner.get("/api/google/callback?state=made-up&code=x")) == "expired"
    assert outcome(owner.get("/api/google/callback?state=m%C3%A4de&code=x")) == "expired"
    assert outcome(owner.get("/api/google/callback")) == "expired"
    assert not fake.calls
    assert outcome(owner.get(back)) == "connected"
    assert outcome(owner.get(back)) == "expired"
    assert len(fake.calls) == 1


def test_an_answer_for_another_browser_is_refused(owner, fake):
    """Someone sent a link that would connect the attacker's Google account."""
    admin = User.objects.create_user("ada@example.com", PASSWORD, name="Ada")
    member_of(admin, Organisation.objects.get(), role="admin")
    other = Client(enforce_csrf_checks=True)
    send(other, "post", "/api/login", {"email": "ada@example.com", "password": PASSWORD})
    back = fake.allow(start(owner))
    start(other)
    assert outcome(other.get(back)) == "expired"
    assert outcome(Client().get(back)) == "expired"
    assert not fake.calls and not WorkspaceConnection.objects.exists()


def test_an_old_start_is_refused(owner, fake, monkeypatch):
    back = fake.allow(start(owner))
    now = google_api.time.time()
    monkeypatch.setattr(google_api.time, "time", lambda: now + google_api.PENDING_SECONDS + 1)
    assert outcome(owner.get(back)) == "expired"
    assert not fake.calls


def test_a_changed_verifier_or_another_issuer_connects_nothing(owner, fake):
    back = fake.allow(start(owner))
    session = owner.session
    session[google_api.PENDING] = {**session[google_api.PENDING], "verifier": "v" * 64}
    session.save()
    assert outcome(owner.get(back)) == "failed"
    assert outcome(owner.get(fake.allow(start(owner)) + "&iss=https://evil.example")) == "failed"
    assert not WorkspaceConnection.objects.exists()
    assert outcome(owner.get(fake.allow(start(owner)) + "&iss=https://accounts.google.com")) == "connected"


@pytest.mark.parametrize(
    ("change", "how"),
    [
        ({"scope": "openid"}, "scope"),
        ({"scope": ""}, "scope"),
        ({"refresh": False}, "failed"),
        ({"down": True}, "failed"),
        ({"error": "invalid_client"}, "keys"),
        ({"error": "invalid_grant"}, "failed"),
    ],
)
def test_a_grant_that_is_no_use_is_not_kept(owner, fake, change, how):
    back = fake.allow(start(owner))
    for name, value in change.items():
        setattr(fake, name, value)
    assert outcome(owner.get(back)) == how
    assert not WorkspaceConnection.objects.exists()


def test_saying_no_at_google(owner, fake):
    state = parse_qs(urlsplit(start(owner)).query)["state"][0]
    assert outcome(owner.get(f"/api/google/callback?state={state}&error=access_denied")) == "denied"
    assert not fake.calls


def _role(client: Client, role: str) -> None:
    Membership.objects.filter(user_id=client.session["_auth_user_id"]).update(role=role)


def test_someone_demoted_part_way_connects_nothing(owner, fake):
    back = fake.allow(start(owner))
    # Between Google's answer and the save: the role is read again under lock.
    fake.before_answer = lambda: _role(owner, "member")
    assert outcome(owner.get(back)) == "not-allowed"
    _role(owner, "owner")
    fake.before_answer = lambda: None
    back = fake.allow(start(owner))
    _role(owner, "member")
    # A member with no access row is in no workspace.
    assert outcome(owner.get(back)) == "moved"
    assert not WorkspaceConnection.objects.exists()


def test_moving_to_another_workspace_part_way_connects_neither(owner, fake):
    second = Workspace.objects.create(organisation=Organisation.objects.get(), name="Second")
    back = fake.allow(start(owner))
    send(owner, "post", "/api/session/workspace", {"workspace": str(second.id)})
    assert outcome(owner.get(back)) == "moved"
    assert not WorkspaceConnection.objects.exists() and not fake.calls


@pytest.mark.parametrize("role", ["member", "viewer", "guest"])
def test_only_owners_and_admins_see_or_change_it(owner, fake, role):
    connect(owner, fake)
    from accounts.models import WorkspaceAccess

    person = User.objects.create_user("mo@example.com", PASSWORD, name="Mo")
    membership = Membership.objects.create(
        user=person, organisation=Organisation.objects.get(), role="member"
    )
    WorkspaceAccess.objects.create(workspace=Workspace.objects.get(), membership=membership, role=role)
    mo = Client(enforce_csrf_checks=True)
    send(mo, "post", "/api/login", {"email": "mo@example.com", "password": PASSWORD})
    assert mo.get("/api/google").status_code == 403
    for path in ("connect", "disconnect", "check"):
        assert send(mo, "post", f"/api/google/{path}", {"level": "workspace"}).status_code == 403
    assert WorkspaceConnection.objects.count() == 1


def test_a_workspaces_own_connection_is_not_seen_from_its_sibling(owner, fake):
    connect(owner, fake, "workspace")
    connect(owner, fake, "organisation")
    first = Workspace.objects.get()
    second = Workspace.objects.create(organisation=first.organisation, name="Second")
    send(owner, "post", "/api/session/workspace", {"workspace": str(second.id)})
    status = owner.get("/api/google").json()
    assert status["workspace"] is None and status["organisation"] is not None
    send(owner, "post", "/api/google/disconnect", {"level": "workspace"})
    assert WorkspaceConnection.objects.filter(workspace=first).exists()


@pytest.mark.parametrize(
    ("origins", "host", "expected"),
    [
        ([], "testserver", "http://testserver"),
        (["https://briefs.example.com"], "testserver", "https://briefs.example.com"),
        (["https://a.example.com", "https://b.example.com"], "b.example.com", "https://b.example.com"),
        (["https://*.example.com"], "testserver", "http://testserver"),
    ],
)
def test_google_only_returns_to_this_installs_own_address(owner, fake, settings, origins, host, expected):
    settings.DEBUG = False
    settings.ALLOWED_HOSTS = ["testserver", "b.example.com"]
    settings.CSRF_TRUSTED_ORIGINS = origins
    response = owner.get("/api/google", headers={"host": host})
    assert response.json()["redirect_uri"] == f"{expected}/api/google/callback"


def test_a_made_up_host_or_landing_is_ignored(owner, fake, settings):
    settings.ALLOWED_HOSTS = ["testserver"]
    assert owner.get("/api/google", headers={"host": "evil.example"}).status_code == 400
    back = fake.allow(start(owner)) + "&next=https://evil.example&redirect_uri=https://evil.example"
    response = owner.get(back)
    assert response["Location"] == "/settings/sites?google=connected"
    assert fake.calls[0][1]["redirect_uri"] == "http://testserver/api/google/callback"


def test_a_withdrawn_grant_shows_reconnect_and_connecting_again_clears_it(owner, fake):
    connect(owner, fake)
    fake.live.clear()
    checked = send(owner, "post", "/api/google/check", {}).json()
    assert checked["workspace"]["problem"] == "reconnect"
    connect(owner, fake)
    assert WorkspaceConnection.objects.count() == 1
    # The one it replaced was not revoked: that would have ended the new one too.
    assert not [c for c in fake.calls if c[0] == google.REVOKE_URL]
    assert send(owner, "post", "/api/google/check", {}).json()["workspace"]["problem"] == ""


def test_google_being_down_changes_nothing_and_refused_keys_are_named(owner, fake):
    connect(owner, fake)
    fake.down = True
    assert send(owner, "post", "/api/google/check", {}).json()["workspace"]["problem"] == ""
    fake.down, fake.error = False, "invalid_client"
    assert send(owner, "post", "/api/google/check", {}).json()["workspace"]["problem"] == "keys"


def test_an_answer_about_a_replaced_grant_is_dropped(owner, fake):
    connect(owner, fake)
    workspace = Workspace.objects.get()
    old = connections.find("workspace", workspace)
    connect(owner, fake)
    fake.live.discard(connections._token(old))
    with pytest.raises(google.Withdrawn):
        connections.access_token(old, workspace)
    assert connections.find("workspace", workspace).problem == ""


def test_a_changed_link_key_shows_reconnect_and_can_still_be_disconnected(owner, fake, settings):
    connect(owner, fake)
    settings.LINK_KEY = "another key entirely"
    assert send(owner, "post", "/api/google/check", {}).json()["workspace"]["problem"] == "reconnect"
    gone = send(owner, "post", "/api/google/disconnect", {"level": "workspace"}).json()
    # Nothing could be sent to Google, so the person is told to remove it there.
    assert gone["revoked"] is False and gone["workspace"] is None


def test_a_token_is_forgotten_even_when_google_cannot_be_told(owner, fake):
    connect(owner, fake)
    fake.down = True
    gone = send(owner, "post", "/api/google/disconnect", {"level": "workspace"}).json()
    assert gone["revoked"] is False and not WorkspaceConnection.objects.exists()


def test_the_token_is_sealed_and_bound_to_its_row(owner, fake):
    connect(owner, fake)
    connect(owner, fake, "organisation")
    own, shared = WorkspaceConnection.objects.get(), OrganisationConnection.objects.get()
    with database.cursor() as cursor:
        for table in ("googledata_workspaceconnection", "googledata_organisationconnection"):
            cursor.execute(f"SELECT * FROM {table}")
            assert "sentinel" not in str(cursor.fetchall())
    assert connections._token(own).startswith("1//refresh-sentinel")
    own.token_sealed = shared.token_sealed
    assert connections._token(own) is None
    # Another kind of secret's label never opens it.
    assert linktokens.unseal(shared.token_sealed) is None
    assert read_secret(shared.id, shared.token_sealed) is None


def test_no_secret_reaches_a_response_or_a_log(owner, fake, caplog):
    caplog.set_level(logging.DEBUG)
    bodies = []

    def keep(response):
        bodies.append(response.content.decode() + json.dumps(dict(response.headers)))
        return response

    connect(owner, fake)
    connect(owner, fake, "organisation")
    keep(owner.get("/api/google"))
    keep(send(owner, "post", "/api/google/check", {}))
    fake.error = "invalid_grant"
    keep(owner.get(fake.allow(start(owner))))
    keep(send(owner, "post", "/api/google/check", {}))
    fake.error, fake.down = None, True
    keep(owner.get(fake.allow(start(owner))))
    keep(send(owner, "post", "/api/google/disconnect", {"level": "workspace"}))
    fake.down = False
    keep(send(owner, "post", "/api/google/disconnect", {"level": "organisation"}))
    logged = "\n".join(redact(r.getMessage()) + str(r.exc_info or "") for r in caplog.records)
    for text in [*bodies, logged]:
        assert "sentinel" not in text


@pytest.mark.parametrize("make", [lambda: google._post(google.TOKEN_URL, {"code": "sentinel"})])
def test_a_failure_carries_nothing_that_was_sent(fake, make):
    fake.down = True
    with pytest.raises(google.Unreachable) as caught:
        make()
    assert caught.value.__suppress_context__ and str(caught.value) == ""


def test_the_address_google_returns_to_is_redacted():
    line = '"GET /api/google/callback?state=s3cret&iss=x&code=4%2F0Ab-code HTTP/1.1" 302'
    assert redact(line) == '"GET /api/google/callback?[redacted] HTTP/1.1" 302'
    assert "code" not in redact("/api/google/callback%3Fcode=4/0Ab").removeprefix("/api/google/callback")


def test_deleting_the_last_workspace_takes_the_organisations_connection(owner, fake):
    connect(owner, fake)
    connect(owner, fake, "organisation")
    from django.db import transaction

    first = Workspace.objects.get()
    second = Workspace.objects.create(organisation=first.organisation, name="Second")
    with transaction.atomic():
        delete_workspace(lock(first.id))
    assert not WorkspaceConnection.objects.exists() and OrganisationConnection.objects.exists()
    with transaction.atomic():
        delete_workspace(lock(second.id))
    assert not OrganisationConnection.objects.exists()


def test_two_people_connecting_at_once_leave_one_connection(owner, fake):
    workspace = Workspace.objects.get()
    user = User.objects.get()
    ready = threading.Barrier(2)
    errors: list[BaseException] = []

    def go(n: int) -> None:
        try:
            ready.wait(10)
            connections.save("organisation", workspace, user.pk, f"1//token-{n}")
        except BaseException as e:
            errors.append(e)
        finally:
            database.close()

    threads = [threading.Thread(target=go, args=(n,)) for n in range(2)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert not errors and OrganisationConnection.objects.count() == 1
