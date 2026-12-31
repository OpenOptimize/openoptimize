"""Connecting Google to read Search Console: docs/decisions/0070. Google is a stand-in that
answers httpx's own transport, so everything up to the socket is the app's."""

import base64
import hashlib
import json
import logging
import threading
import uuid
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from django.contrib.sessions.models import Session
from django.db import connection as database
from django.db import transaction
from django.test import Client
from django.utils import timezone

from accounts.models import Membership, Organisation, User, Workspace
from briefs import linktokens
from config.redact import redact
from googledata import api as google_api
from googledata import connections, console, google
from googledata.models import ConnectAttempt, Ending, OrganisationConnection, WorkspaceConnection
from publicapi.models import read_secret
from workspaces.delete import delete_workspace, lock

from .helpers import member_of, send

pytestmark = pytest.mark.django_db(transaction=True)

CLIENT_SECRET = "client-secret-sentinel-0123456789"
PASSWORD = "a long enough passphrase"
# An account that isn't there.
NOTHING = {"account": "00000000-0000-4000-8000-000000000000", "revision": "x"}


CLIENT_ID = "client-id.apps.googleusercontent.com"


def id_token(**claims) -> str:
    """What Google says about the account. Only the middle part is read."""
    said = {"iss": google.ISSUER, "aud": CLIENT_ID, "sub": "1001", "email": "sam@agency.example", **claims}
    body = base64.urlsafe_b64encode(json.dumps(said).encode()).rstrip(b"=").decode()
    return f"header.{body}.signature"


class FakeGoogle:
    """Google's token and revoke endpoints, with PKCE checked as Google does."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.codes: dict[str, str] = {}  # code -> challenge
        self.live: dict[str, object] = {}  # refresh token -> its scope
        self.scope: object = f"openid {google.EMAIL_SCOPE} {google.SCOPES[google.SEARCH_CONSOLE]}"
        self.id_token: object = id_token()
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
        if str(request.url) == console.BASE:
            return httpx.Response(200, json={})
        assert str(request.url) == google.TOKEN_URL
        assert data["client_secret"] == CLIENT_SECRET
        if data["grant_type"] == "refresh_token":
            if data["refresh_token"] not in self.live:
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(
                200, json={"access_token": "ya29.sentinel", "scope": self.live[data["refresh_token"]]}
            )
        challenge = self.codes.pop(data["code"], None)
        verifier = hashlib.sha256(data["code_verifier"].encode()).digest()
        if challenge != base64.urlsafe_b64encode(verifier).rstrip(b"=").decode():
            return httpx.Response(400, json={"error": "invalid_grant"})
        token = f"1//refresh-sentinel-{len(self.calls)}"
        self.live[token] = self.scope
        body = {
            "access_token": "ya29.sentinel",
            "expires_in": 3599,
            "scope": self.scope,
            "id_token": self.id_token,
        }
        return httpx.Response(200, json={**body, **({"refresh_token": token} if self.refresh else {})})


@pytest.fixture
def fake(monkeypatch, settings) -> FakeGoogle:
    settings.GOOGLE_CLIENT_ID = CLIENT_ID
    settings.GOOGLE_CLIENT_SECRET = CLIENT_SECRET
    settings.CSRF_TRUSTED_ORIGINS = []
    found = FakeGoogle()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda t, r: found.answer(t, r))
    return found


def accounts(client: Client) -> list[dict]:
    return client.get("/api/google").json()["accounts"]


def at(status: dict, level: str = "workspace") -> dict | None:
    """The first account at this level."""
    return next((a for a in status["accounts"] if a["level"] == level), None)


def start(
    client: Client, level: str = "workspace", product: str = "search_console", account: dict | None = None
) -> str:
    body = {"product": product, "level": level}
    if account:
        body |= {"account": account["id"], "revision": account["revision"]}
    response = send(client, "post", "/api/google/connect", body)
    assert response.status_code == 200, response.content
    return response.json()["url"]


def disconnect(client: Client, level: str = "workspace", account: dict | None = None):
    row = account or at(client.get("/api/google").json(), level)
    seen = {"account": row["id"], "revision": row["revision"]} if row else NOTHING
    return send(client, "post", "/api/google/disconnect", seen)


def outcome(response) -> str:
    assert response.status_code == 302, response.content
    where = urlsplit(response["Location"])
    assert where.path == "/settings/integrations"
    assert response["Cache-Control"] == "no-store"
    return parse_qs(where.query)["google"][0]


def connect(
    client: Client, fake: FakeGoogle, level: str = "workspace", product: str = "search_console"
) -> None:
    fake.scope = f"openid {google.EMAIL_SCOPE} {google.SCOPES[product]}"
    assert outcome(client.get(fake.allow(start(client, level, product)))) == "connected"


def test_without_keys_nothing_can_be_connected(owner, settings):
    settings.CSRF_TRUSTED_ORIGINS = []
    status = owner.get("/api/google").json()
    assert status["configured"] is False and status["accounts"] == []
    assert status["redirect_uri"] == "http://testserver/api/google/callback"
    assert (
        send(
            owner, "post", "/api/google/connect", {"product": "search_console", "level": "workspace"}
        ).status_code
        == 409
    )


def test_it_asks_for_read_only_search_console_and_an_email_address_with_pkce(owner, fake):
    url = start(owner)
    query = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
    assert query["scope"] == "openid email https://www.googleapis.com/auth/webmasters.readonly"
    assert (query["access_type"], query["prompt"]) == ("offline", "select_account consent")
    assert query["code_challenge_method"] == "S256" and len(query["code_challenge"]) == 43
    assert "include_granted_scopes" not in query
    attempt = ConnectAttempt.objects.get()
    assert attempt.verifier not in url and CLIENT_SECRET not in url
    assert query["state"] not in str(vars(attempt))


def test_each_product_asks_for_its_own_access_only(fake):
    asked = {}
    for product in (google.SEARCH_CONSOLE, google.ANALYTICS):
        url = google.authorise_url(product, "state", "verifier", "https://x.example/back")
        asked[product] = parse_qs(urlsplit(url).query)["scope"][0]
    assert asked == {
        "search_console": "openid email https://www.googleapis.com/auth/webmasters.readonly",
        "analytics": "openid email https://www.googleapis.com/auth/analytics.readonly",
    }


def _trade(fake, product: str) -> google.Grant:
    url = google.authorise_url(product, "state", "verifier", "https://x.example/back")
    fake.allow(url, "code-c")
    return google.trade_code(product, "code-c", "verifier", "https://x.example/back")


def test_a_grant_names_the_account_and_never_shows_its_token(fake):
    grant = _trade(fake, google.SEARCH_CONSOLE)
    assert (grant.subject, grant.email) == ("1001", "sam@agency.example")
    assert grant.token.startswith("1//refresh-sentinel") and "sentinel" not in repr(grant)
    # Search Console was allowed, which says nothing about Analytics.
    with pytest.raises(google.ScopeMissing):
        _trade(fake, google.ANALYTICS)
    with pytest.raises(google.Withdrawn):
        google.fresh_access(google.ANALYTICS, grant.token)


@pytest.mark.parametrize(
    "said",
    [
        None,
        7,
        "",
        "not-a-token",
        "a.!!!.c",
        "a.bm90IGpzb24.c",
        "a.W10.c",
        id_token(aud="someone-else"),
        id_token(iss="https://evil.example"),
        id_token(sub=""),
        id_token(sub=7),
        id_token(sub="1" * 256),
        id_token(sub="1\x00"),
    ],
)
def test_an_account_google_does_not_name_is_not_kept(owner, fake, said):
    back = fake.allow(start(owner))
    fake.id_token = said
    assert outcome(owner.get(back)) == "failed"
    assert not WorkspaceConnection.objects.exists()


@pytest.mark.parametrize("email", [None, 7, "", "x" * 400, "a\x00@b.example"])
def test_an_account_without_a_usable_address_still_counts(fake, email):
    fake.id_token = id_token(email=email)
    grant = _trade(fake, google.SEARCH_CONSOLE)
    assert (grant.subject, grant.email) == ("1001", "")


@pytest.mark.parametrize(
    ("level", "model"), [("workspace", WorkspaceConnection), ("organisation", OrganisationConnection)]
)
def test_an_owner_connects_and_disconnects(owner, fake, level, model):
    connect(owner, fake, level)
    row = model.objects.get()
    status = owner.get("/api/google").json()
    assert at(status, level)["connected_by"] == "Sam" and at(status, level)["problem"] == ""
    assert (WorkspaceConnection.objects.count() + OrganisationConnection.objects.count()) == 1
    assert connections.access_token(row, Workspace.objects.get()) == "ya29.sentinel"

    gone = disconnect(owner, level).json()
    assert gone["ended"] == "ended" and gone["accounts"] == []
    assert not model.objects.exists() and fake.calls[-1][0] == google.REVOKE_URL
    # Again asks Google nothing, and never claims to have told it.
    calls = len(fake.calls)
    assert disconnect(owner, level).status_code == 409
    assert len(fake.calls) == calls


def test_a_state_works_once_and_a_wrong_one_cancels_nothing(owner, fake):
    back = fake.allow(start(owner))
    assert outcome(owner.get("/api/google/callback?state=made-up&code=x")) == "expired"
    assert outcome(owner.get("/api/google/callback?state=m%C3%A4de&code=x")) == "expired"
    assert outcome(owner.get("/api/google/callback")) == "expired"
    assert not fake.calls
    assert outcome(owner.get(back)) == "connected"
    assert outcome(owner.get(back)) == "expired"
    # The code traded once, and the new grant tried once.
    assert [c[1]["grant_type"] for c in fake.calls] == ["authorization_code", "refresh_token"]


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


def test_an_old_start_is_refused(owner, fake):
    back = fake.allow(start(owner))
    ConnectAttempt.objects.update(started=timezone.now() - google_api.PENDING_FOR)
    assert outcome(owner.get(back)) == "expired"
    assert not fake.calls


def test_a_changed_verifier_or_another_issuer_connects_nothing(owner, fake):
    back = fake.allow(start(owner))
    ConnectAttempt.objects.update(verifier="v" * 64)
    assert outcome(owner.get(back)) == "failed"
    assert outcome(owner.get(fake.allow(start(owner)) + "&iss=https://evil.example")) == "failed"
    assert not WorkspaceConnection.objects.exists()
    assert outcome(owner.get(fake.allow(start(owner)) + "&iss=https://accounts.google.com")) == "connected"


@pytest.mark.parametrize(
    ("change", "how"),
    [
        ({"scope": "openid"}, "scope"),
        ({"scope": ""}, "scope"),
        ({"scope": None}, "scope"),
        ({"scope": 7}, "scope"),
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
    assert outcome(owner.get(back)) == "not-allowed"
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
        body = {"product": "search_console", "level": "workspace", **NOTHING}
        assert send(mo, "post", f"/api/google/{path}", body).status_code == 403
    assert WorkspaceConnection.objects.count() == 1


def test_a_workspaces_own_connection_is_not_seen_from_its_sibling(owner, fake):
    connect(owner, fake, "workspace")
    connect(owner, fake, "organisation")
    first = Workspace.objects.get()
    second = Workspace.objects.create(organisation=first.organisation, name="Second")
    send(owner, "post", "/api/session/workspace", {"workspace": str(second.id)})
    status = owner.get("/api/google").json()
    assert at(status) is None and at(status, "organisation") is not None
    disconnect(owner, "workspace")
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
    assert response["Location"] == "/settings/integrations?google=connected&product=search_console"
    assert fake.calls[0][1]["redirect_uri"] == "http://testserver/api/google/callback"


def test_a_withdrawn_grant_shows_reconnect_and_connecting_again_clears_it(owner, fake):
    connect(owner, fake)
    fake.live.clear()
    checked = send(owner, "post", "/api/google/check", {}).json()
    assert at(checked)["problem"] == "reconnect"
    connect(owner, fake)
    assert WorkspaceConnection.objects.count() == 1
    # The one it replaced was not revoked: that would have ended the new one too.
    assert not [c for c in fake.calls if c[0] == google.REVOKE_URL]
    assert at(send(owner, "post", "/api/google/check", {}).json())["problem"] == ""


def test_google_being_down_changes_nothing_and_refused_keys_are_named(owner, fake):
    connect(owner, fake)
    fake.down = True
    assert at(send(owner, "post", "/api/google/check", {}).json())["problem"] == ""
    fake.down, fake.error = False, "invalid_client"
    assert at(send(owner, "post", "/api/google/check", {}).json())["problem"] == "keys"


def test_an_answer_about_a_replaced_grant_is_dropped(owner, fake):
    connect(owner, fake)
    workspace = Workspace.objects.get()
    old = connections.accounts("search_console", workspace)[0]
    connect(owner, fake)
    fake.live.pop(connections._token(old))
    with pytest.raises(google.Withdrawn):
        connections.access_token(old, workspace)
    assert connections.accounts("search_console", workspace)[0].problem == ""


def test_a_changed_link_key_shows_reconnect_and_can_still_be_disconnected(owner, fake, settings):
    connect(owner, fake)
    settings.LINK_KEY = "another key entirely"
    assert at(send(owner, "post", "/api/google/check", {}).json())["problem"] == "reconnect"
    gone = disconnect(owner, "workspace").json()
    # Nothing could be sent to Google, so the person is told to remove it there.
    assert gone["ended"] == "untold" and gone["accounts"] == []


def test_a_token_is_forgotten_even_when_google_cannot_be_told(owner, fake):
    connect(owner, fake)
    fake.down = True
    gone = disconnect(owner, "workspace").json()
    assert gone["ended"] == "untold" and not WorkspaceConnection.objects.exists()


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
    keep(disconnect(owner, "workspace"))
    fake.down = False
    keep(disconnect(owner, "organisation"))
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


def test_deleting_the_last_workspace_takes_the_organizations_connection(owner, fake):
    connect(owner, fake)
    connect(owner, fake, "organisation")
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
            grant = google.Grant(f"1//token-{n}", "1001", "sam@agency.example")
            connections.save("search_console", "organisation", workspace, user.pk, grant)
        except BaseException as e:
            errors.append(e)
        finally:
            database.close()

    threads = [threading.Thread(target=go, args=(n,)) for n in range(2)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert not errors
    assert OrganisationConnection.objects.count() == 1


def test_the_same_answer_twice_at_once_is_used_once(owner, fake):
    back = fake.allow(start(owner))
    ready = threading.Barrier(2)
    found = []

    def go() -> None:
        client = Client()
        client.cookies = owner.cookies
        try:
            ready.wait(10)
            found.append(outcome(client.get(back)))
        finally:
            database.close()

    threads = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert sorted(found) == ["connected", "expired"]
    assert sum("code" in c[1] for c in fake.calls) == 1


def test_a_switch_or_sign_out_while_google_answers_is_kept(owner, fake):
    second = Workspace.objects.create(organisation=Organisation.objects.get(), name="Second")
    other_tab = Client(enforce_csrf_checks=True)
    other_tab.cookies = owner.cookies

    def switch() -> None:
        fake.before_answer = lambda: None
        assert (
            send(other_tab, "post", "/api/session/workspace", {"workspace": str(second.id)}).status_code
            == 200
        )

    back = fake.allow(start(owner))
    fake.before_answer = switch
    assert outcome(owner.get(back)) == "moved"
    assert owner.get("/api/session").json()["workspace"]["id"] == str(second.id)

    back = fake.allow(start(owner))
    key = owner.session.session_key

    def sign_out() -> None:
        fake.before_answer = lambda: None
        Session.objects.filter(session_key=key).delete()

    fake.before_answer = sign_out
    assert outcome(owner.get(back)) == "moved"
    assert not Session.objects.filter(session_key=key).exists()
    assert not WorkspaceConnection.objects.exists()


def test_google_returns_to_the_address_the_browser_is_on(owner, fake, settings):
    settings.CSRF_TRUSTED_ORIGINS = ["https://briefs.example.com"]

    def ask(origin: str):
        owner.get("/api/session")
        return owner.post(
            "/api/google/connect",
            data=json.dumps({"product": "search_console", "level": "workspace"}),
            content_type="application/json",
            headers={"X-CSRFToken": owner.cookies["csrftoken"].value, "origin": origin},
        )

    for origin in ("http://testserver", "https://briefs.example.com"):
        query = parse_qs(urlsplit(ask(origin).json()["url"]).query)
        assert query["redirect_uri"] == [f"{origin}/api/google/callback"]
    assert ask("https://evil.example").status_code == 403


def test_a_check_by_someone_demoted_meanwhile_writes_nothing(owner, fake):
    connect(owner, fake)
    fake.live.clear()
    fake.before_answer = lambda: _role(owner, "member")
    assert send(owner, "post", "/api/google/check", {}).status_code == 403
    assert WorkspaceConnection.objects.get().problem == ""


def test_disconnecting_never_reaches_a_connection_made_since(owner, fake):
    connect(owner, fake)
    [seen] = accounts(owner)
    connect(owner, fake)
    stale = disconnect(owner, account=seen)
    assert stale.status_code == 409 and WorkspaceConnection.objects.exists()
    assert not [c for c in fake.calls if c[0] == google.REVOKE_URL]


def test_nothing_connects_anywhere_while_google_is_ending_a_grant(owner, fake):
    connect(owner, fake)
    [seen] = accounts(owner)
    first = Workspace.objects.get()
    second = Workspace.objects.create(organisation=first.organisation, name="Second")
    during = []
    new = google.Grant("1//new", "1001", "sam@agency.example")

    def reconnect() -> None:
        fake.before_answer = lambda: None
        # Another workspace of the organization, whose connection may be the same account.
        with pytest.raises(connections.Busy):
            connections.save("search_console", "workspace", second, User.objects.get().pk, new)
        again = disconnect(owner, account=seen)
        during.append(again.status_code)
        # The workspace it was started from can go meanwhile.
        with transaction.atomic():
            delete_workspace(lock(first.id))

    fake.before_answer = reconnect
    user = User.objects.get().pk
    assert connections.disconnect(first, user, uuid.UUID(seen["id"]), seen["revision"]) == "ended"
    assert during == [409]
    assert not WorkspaceConnection.objects.exists() and not connections._being_ended()
    connections.save("search_console", "workspace", second, User.objects.get().pk, new)


def test_a_disconnect_that_died_part_way_stops_counting(owner, fake):
    Ending.objects.create(started=timezone.now() - connections.ENDING_FOR)
    connect(owner, fake)
    assert disconnect(owner).json()["ended"] == "ended"
    assert not connections._being_ended()
    connect(owner, fake)


def test_a_password_changed_while_google_answers_ends_the_attempt(owner, fake):
    back = fake.allow(start(owner))

    def change() -> None:
        fake.before_answer = lambda: None
        user = User.objects.get()
        user.set_password("another long passphrase")
        user.save()

    fake.before_answer = change
    assert outcome(owner.get(back)) == "moved"
    assert not WorkspaceConnection.objects.exists()


def test_a_late_answer_never_clears_a_newer_reconnect(owner, fake):
    connect(owner, fake)
    workspace = Workspace.objects.get()

    def withdrawn() -> None:
        fake.before_answer = lambda: None
        live = dict(fake.live)
        fake.live.clear()
        connections.check(workspace, User.objects.get().pk)
        fake.live.update(live)  # The first answer was made before the grant ended.

    fake.before_answer = withdrawn
    connections.check(workspace, User.objects.get().pk)
    assert WorkspaceConnection.objects.get().problem == "reconnect"


def test_a_check_google_never_answers_shows_nothing_to_someone_demoted(owner, fake, monkeypatch):
    connect(owner, fake)

    def slow(product: str, token: str) -> str:
        _role(owner, "member")
        raise google.Unreachable

    monkeypatch.setattr(google, "fresh_access", slow)
    assert send(owner, "post", "/api/google/check", {}).status_code == 403


def test_deleting_the_last_workspace_takes_an_account_only_the_connection_named(owner, fake):
    connect(owner, fake, "organisation")
    gone = User.objects.create_user("left@example.com", PASSWORD, name="Left")
    OrganisationConnection.objects.update(connected_by=gone)
    with transaction.atomic():
        delete_workspace(lock(Workspace.objects.get().id))
    assert not User.objects.filter(id=gone.id).exists()


def test_an_old_consent_screen_never_replaces_a_connection_made_since(owner, fake):
    connect(owner, fake)
    [seen] = accounts(owner)
    old = fake.allow(start(owner, account=seen), "code-old-0123456789012345")
    connect(owner, fake)
    kept = WorkspaceConnection.objects.get().token_sealed
    assert outcome(owner.get(old)) == "replaced"
    assert WorkspaceConnection.objects.get().token_sealed == kept


def test_nothing_connects_for_a_while_after_google_did_not_answer_a_revocation(owner, fake):
    connect(owner, fake)
    [seen] = accounts(owner)
    fake.down = True
    assert disconnect(owner).json()["ended"] == "untold"
    fake.down = False
    assert outcome(owner.get(fake.allow(start(owner)))) == "busy"
    # Asking again never says Google was told.
    assert disconnect(owner, account=seen).status_code == 409
    Ending.objects.update(started=timezone.now() - connections.ENDING_FOR)
    again = disconnect(owner, account=seen)
    assert again.status_code == 409 and "already disconnected" in again.json()["detail"]
    connect(owner, fake)


def test_a_stale_page_never_sets_out_to_replace_a_connection_it_did_not_show(owner, fake):
    connect(owner, fake)
    [seen] = accounts(owner)
    connect(owner, fake)
    body = {"product": "search_console", "level": "workspace", "account": seen["id"]}
    stale = send(owner, "post", "/api/google/connect", {**body, "revision": seen["revision"]})
    assert stale.status_code == 409 and not ConnectAttempt.objects.exists()


def test_the_wait_after_an_unanswered_revocation_starts_when_it_failed(owner, fake, monkeypatch):
    connect(owner, fake)
    seen: list = []

    def slow(token: str) -> bool:
        Ending.objects.update(started=timezone.now() - connections.ENDING_FOR)
        seen.append(timezone.now())
        return False

    monkeypatch.setattr(google, "revoke", slow)
    disconnect(owner)
    assert Ending.objects.get().started >= seen[0]


def test_a_grant_given_before_another_ending_finished_is_not_kept(owner, fake, monkeypatch):
    connect(owner, fake)
    trade = google.trade_code

    def slow(*args) -> google.Grant:
        token = trade(*args)
        # Elsewhere on the install, the same account is disconnected from start to finish.
        disconnect(owner)
        return token

    monkeypatch.setattr(google, "trade_code", slow)
    assert outcome(owner.get(fake.allow(start(owner, "organisation"), "code-b-012345678901234567"))) == "busy"
    assert not OrganisationConnection.objects.exists()
    monkeypatch.setattr(google, "trade_code", trade)
    connect(owner, fake)
