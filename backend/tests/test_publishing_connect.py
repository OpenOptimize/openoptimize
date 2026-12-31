"""Connecting a WordPress site: finding it, signing in, the faults, who may, and what never
leaks. Replays the recordings of the #260 spike, with no network. See docs/decisions/0068."""

import asyncio
import base64
import contextlib
import importlib.util
import io
import logging
import re
import socket
import ssl
import threading
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, quote, urlsplit

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from django.contrib.sessions.models import Session
from django.utils import timezone

from accounts.models import Membership, Organisation, User, Workspace, WorkspaceAccess
from config.redact import redact
from publishing import connect, requests, wordpress
from publishing.models import PublishConnection
from sites.models import Site

from .helpers import send
from .wordpress_fixtures import SITE, load, response_for

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "abcd EFGH 1234 ijkl MNOP 5678"
BARE = PASSWORD.replace(" ", "")
PUBLIC = "93.184.216.34"
API = "/api/publishing"
# Kept from before any test stops the network, for the one that talks to itself.
REAL_REQUEST = httpx.AsyncHTTPTransport.handle_async_request


class FakeWeb:
    """Answers by full address, as recorded, and keeps every request made."""

    def __init__(self) -> None:
        self.answers: dict[str, httpx.Response | Exception] = {}
        self.names: dict[str, list[str]] = {}
        self.seen: list[httpx.Request] = []
        self.connected: list[str] = []

    def recorded(self, group: str, name: str) -> None:
        fixture = load(group, name)
        self.answers[fixture["request"]["url"]] = response_for(fixture)

    def page(self, url: str, status: int = 200, text: str = "<html>", **headers: str) -> None:
        self.answers[url] = httpx.Response(
            status, text=text, headers={"content-type": "text/html", **headers}
        )

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.connected.append(request.url.host)
        named = request.url.copy_with(netloc=request.headers["host"].encode())
        request.extensions["named"] = str(named)
        self.seen.append(request)
        answer = self.answers.get(str(named))
        if isinstance(answer, Exception):
            raise answer
        if answer is None:
            answer = httpx.Response(404, text="<html>Not here", headers={"content-type": "text/html"})
        # Read as a stream, as from a real connection.
        return httpx.Response(
            answer.status_code, headers=answer.headers, stream=httpx.ByteStream(answer.content)
        )

    def addresses(self, *, signed_in: bool) -> list[str]:
        return [r.extensions["named"] for r in self.seen if ("authorization" in r.headers) is signed_in]


@pytest.fixture
def web(monkeypatch, settings) -> FakeWeb:
    settings.PUBLISH_ALLOW_PRIVATE = False
    fake = FakeWeb()
    monkeypatch.setattr(requests, "_resolve", lambda host: fake.names.get(host, [PUBLIC]))
    monkeypatch.setattr(
        requests, "_client", lambda timeout: httpx.AsyncClient(transport=httpx.MockTransport(fake.handle))
    )
    return fake


ROOT = f"{SITE}/wp-json/"
FIELDS = "_fields=name,description,url,home,gmt_offset,timezone_string,namespaces,authentication"


@pytest.fixture
def wp(web) -> FakeWeb:
    """A WordPress that works, signed in to as an editor."""
    home = load("connect", "head-home-link-header")
    web.page(f"{SITE}/", link=home["response"]["headers"]["link"])
    web.recorded("connect", "rest-root")
    web.recorded("connect", "users-me-editor")
    web.recorded("connect", "types-edit-context")
    return web


@pytest.fixture
def workspace(owner) -> Workspace:
    return Workspace.objects.get()


@pytest.fixture
def site(workspace) -> Site:
    return Site.objects.create(workspace=workspace, name="Main", home=f"{SITE}/", is_default=True)


def begin(client, site, address="wp.example.test", **more):
    return send(client, "post", f"{API}/start", {"address": address, "site": str(site.id), **more})


def paste(client, state, login="editor", password=PASSWORD):
    return send(client, "post", f"{API}/finish", {"state": state, "login": login, "password": password})


def approve(client, state, password=BARE, **more):
    given = {"state": state, "site_url": SITE, "user_login": "editor", "password": password, **more}
    return client.get(f"{API}/callback", given, headers={"host": "testserver"})


def connected(client, site) -> PublishConnection:
    made = paste(client, begin(client, site).json()["state"])
    assert made.status_code == 201, made.content
    return PublishConnection.objects.get(id=made.json()["id"])


# --- connecting --------------------------------------------------------------------------------


def test_pasting_a_password_connects_and_shows_who_as(owner, wp, site):
    found = begin(owner, site, name="Live").json()
    assert (found["address"], found["site_title"]) == (SITE, "Spike")
    assert found["profile_url"].startswith(f"{SITE}/wp-admin/profile.php")

    made = paste(owner, found["state"])

    assert made.status_code == 201, made.content
    shown = made.json()
    assert (shown["name"], shown["login"], shown["role"], shown["is_admin"]) == (
        "Live",
        "editor",
        "editor",
        False,
    )
    assert (shown["time_zone"], shown["seo_plugin_found"], shown["stopped"]) == (
        "+00:00",
        "none",
        "",
    )
    assert owner.get(API).json() == {"connections": [shown], "problem": None}
    row = PublishConnection.objects.get()
    assert (row.password, row.rest_root, row.remote_user_id, row.site_id) == (BARE, ROOT, 2, site.id)
    assert "publish_posts" in row.capabilities and "level_7" not in row.capabilities
    # Media and patterns aren't things a draft can become.
    assert [t["rest_base"] for t in row.post_types] == ["posts", "pages"]
    assert [t["singular"] for t in row.post_types] == ["Post", "Page"]
    assert row.home == SITE
    assert row.searched == [
        {"type": "post", "path": "wp/v2/posts"},
        {"type": "page", "path": "wp/v2/pages"},
    ]
    # Finding the site sends no password, and signing in goes only to its REST API.
    assert all(url.startswith(ROOT) for url in wp.addresses(signed_in=True))
    header = "Basic " + base64.b64encode(f"editor:{BARE}".encode()).decode()
    assert {r.headers.get("authorization") for r in wp.seen} == {None, header}


def test_the_approval_screen_connects_once(owner, wp, site, settings):
    settings.CSRF_TRUSTED_ORIGINS = ["https://testserver"]
    found = begin(owner, site).json()
    screen = urlsplit(found["authorise_url"])
    asked = parse_qs(screen.query)
    assert f"{screen.scheme}://{screen.netloc}{screen.path}" == f"{SITE}/wp-admin/authorize-application.php"
    assert asked["app_name"][0].startswith("OpenOptimize on testserver, ")
    back = asked["success_url"][0]
    assert back == f"https://testserver{API}/callback?state={found['state']}"

    done = approve(owner, found["state"])

    assert (done.status_code, done["Location"]) == (302, "/settings/integrations?connected=1")
    assert done["Cache-Control"] == "no-store" and done["Referrer-Policy"] == "no-referrer"
    assert PublishConnection.objects.get().password == BARE
    # The same address again, as from the browser's history.
    assert approve(owner, found["state"])["Location"] == "/settings/integrations?problem=expired"
    assert PublishConnection.objects.count() == 1


@pytest.mark.parametrize(
    ("origin", "offered"),
    [("https://testserver", True), ("http://testserver", False), ("http://127.0.0.1:8000", True)],
)
def test_the_approval_screen_is_only_offered_where_wordpress_will_return(
    owner, wp, site, settings, origin, offered
):
    settings.CSRF_TRUSTED_ORIGINS = [origin]
    found = begin(owner, site).json()
    assert (found["authorise_url"] is not None) is offered
    assert found["approval_needs_https"] is not offered


@pytest.mark.parametrize(
    ("trusted", "host", "offered"),
    [
        ([], "localhost:8000", False),
        ([], "127.0.0.1:8000", True),
        # Listed at another address: 127.0.0.1 is still offered, as the dialog says it will be.
        (["http://localhost:8000"], "127.0.0.1:8000", True),
        (["http://nas.local:8000"], "[::1]:8000", True),
        (["http://nas.local:8000"], "nas.local:8000", False),
        (["https://briefs.example.com", "http://localhost:8000"], "127.0.0.1:8000", True),
        # An https install opened some other way: sent to the https address, they would arrive
        # signed out, with a password already made.
        (["https://briefs.example.com"], "localhost:8000", False),
        (["https://briefs.example.com"], "192.168.1.10:8000", False),
    ],
)
def test_the_approval_screen_at_the_persons_own_computer(settings, rf, trusted, host, offered):
    settings.CSRF_TRUSTED_ORIGINS, settings.ALLOWED_HOSTS = trusted, ["*"]
    screen = f"{SITE}/wp-admin/authorize-application.php"
    found = wordpress.Site(root=ROOT, address=f"{SITE}/", authorise=screen)
    request = rf.post("/", HTTP_HOST=host, HTTP_ORIGIN=f"http://{host}")
    url = connect.authorise_url(request, found, "a-state")
    assert (url is not None) is offered
    if url:
        assert dict(parse_qs(urlsplit(url).query))["success_url"][0].startswith(f"http://{host}/")


def test_the_listed_https_address_of_the_same_name_is_still_signed_in(settings, rf):
    settings.CSRF_TRUSTED_ORIGINS, settings.ALLOWED_HOSTS = ["https://nas.local"], ["*"]
    screen = f"{SITE}/wp-admin/authorize-application.php"
    found = wordpress.Site(root=ROOT, address=f"{SITE}/", authorise=screen)
    request = rf.post("/", HTTP_HOST="nas.local:8000", HTTP_ORIGIN="http://nas.local:8000")
    url = connect.authorise_url(request, found, "a-state")
    back = dict(parse_qs(urlsplit(url).query))["success_url"][0]
    assert back.startswith("https://nas.local/")


def test_a_proxys_rewritten_host_is_not_where_the_person_is(settings, rf):
    settings.CSRF_TRUSTED_ORIGINS, settings.ALLOWED_HOSTS = ["https://briefs.example.com"], ["*"]
    screen = f"{SITE}/wp-admin/authorize-application.php"
    found = wordpress.Site(root=ROOT, address=f"{SITE}/", authorise=screen)
    request = rf.post("/", HTTP_HOST="127.0.0.1:8000", HTTP_ORIGIN="https://other.example.com")
    url = connect.authorise_url(request, found, "a-state")
    back = dict(parse_qs(urlsplit(url).query))["success_url"][0]
    assert back.startswith("https://briefs.example.com/")


def test_a_site_cant_send_people_to_another_sites_approval_screen(owner, wp, site, settings):
    """It would be handed the password that site gives out."""
    settings.CSRF_TRUSTED_ORIGINS = ["https://testserver"]
    root = load("connect", "rest-root")["response"]["json"]
    for screen in ("https://victim.example/wp-admin/authorize-application.php", "javascript:alert(1)", 5):
        root["authentication"]["application-passwords"]["endpoints"]["authorization"] = screen
        wp.answers[f"{ROOT}?{FIELDS}"] = httpx.Response(200, json=root)
        assert begin(owner, site).json()["authorise_url"] is None


def test_the_address_shown_is_where_the_password_goes(owner, wp, site):
    root = load("connect", "rest-root")["response"]["json"] | {"url": "https://victim.example"}
    wp.answers[f"{ROOT}?{FIELDS}"] = httpx.Response(200, json=root)
    assert begin(owner, site).json()["address"] == f"{SITE}/"
    row = connected(owner, site)
    assert row.address == f"{SITE}/"
    row.delete()

    # A home page that hands over to WordPress on another host.
    wp.page("https://front.example/", link=f'<{ROOT}>; rel="https://api.w.org/"')
    found = begin(owner, site, "front.example").json()
    assert found["address"] == f"{SITE}/" and found["profile_url"].startswith(f"{SITE}/wp-admin/")


@pytest.mark.parametrize("root", ["wp-json/", "index.php?rest_route=/", "?rest_route=/"])
def test_the_address_is_worked_out_from_the_rest_root(root):
    root = f"https://a.example/blog/{root}"
    assert wordpress._address("https://b.example", root, "https://c.example/") == "https://a.example/blog/"


def test_a_password_from_another_site_is_not_sent(owner, wp, site):
    state = begin(owner, site).json()["state"]
    back = approve(owner, state, site_url="https://victim.example")
    assert back["Location"].endswith("problem=different")
    assert not wp.addresses(signed_in=True) and not PublishConnection.objects.exists()


def test_only_the_browser_that_started_can_finish(owner, wp, site, workspace):
    state = begin(owner, site).json()["state"]
    ada = User.objects.create_user("ada@example.com", "a-long-password", name="Ada")
    Membership.objects.create(user=ada, organisation=workspace.organisation, role="admin")
    from django.test import Client

    theirs = Client()
    theirs.force_login(ada)

    assert approve(theirs, state)["Location"].endswith("problem=expired")
    assert approve(owner, "made-up")["Location"].endswith("problem=expired")
    assert not PublishConnection.objects.exists() and not wp.addresses(signed_in=True)


def test_an_attempt_runs_out(owner, wp, site, monkeypatch):
    state = begin(owner, site).json()["state"]
    now = connect.time.time()
    monkeypatch.setattr(connect.time, "time", lambda: now + connect.LASTS_SECONDS + 1)
    assert paste(owner, state).status_code == 400
    assert not PublishConnection.objects.exists()


def test_saying_no_in_wordpress_connects_nothing(owner, wp, site):
    state = begin(owner, site).json()["state"]
    back = owner.get(f"{API}/callback", {"state": state, "success": "false"})
    assert back["Location"].endswith("problem=cancelled")
    assert "wasn't approved" in owner.get(API, {"problem": "cancelled"}).json()["problem"]
    assert not PublishConnection.objects.exists()


def test_a_mistyped_password_can_be_corrected(owner, wp, site):
    state = begin(owner, site).json()["state"]
    good = wp.answers[f"{ROOT}wp/v2/users/me?context=edit"]
    wp.recorded("connect", "users-me-wrong-password")
    assert "didn't accept" in paste(owner, state).json()["detail"]
    wp.answers[f"{ROOT}wp/v2/users/me?context=edit"] = good
    assert paste(owner, state).status_code == 201


def test_plain_permalinks_and_a_missing_link_header(owner, wp, site):
    """With plain permalinks `/wp-json/` is the home page, as HTML with a 200."""
    wp.page(f"{SITE}/")
    wp.page(f"{ROOT}?{FIELDS}")
    root = response_for(load("connect", "rest-root"))
    wp.answers[f"{SITE}/?rest_route=/&{FIELDS}"] = root
    wp.answers[f"{SITE}/?rest_route=/wp/v2/users/me&context=edit"] = wp.answers[
        f"{ROOT}wp/v2/users/me?context=edit"
    ]

    assert connected(owner, site).rest_root == f"{SITE}/?rest_route=/"


@pytest.mark.parametrize(
    ("typed", "home"),
    [
        ("example.com", "https://example.com/"),
        (" https://example.com/blog ", "https://example.com/blog/"),
        ("https://example.com/wp-admin/edit.php?x=1#y", "https://example.com/"),
        ("https://example.com/blog/wp-login.php", "https://example.com/blog/"),
    ],
)
def test_the_address_may_be_any_the_person_has_to_hand(web, typed, home):
    assert wordpress.home_address(typed) == home


@pytest.mark.parametrize(
    ("zone", "offset", "shown"),
    [
        ("Australia/Sydney", 11, "Australia/Sydney"),
        ("", "9.5", "+09:30"),
        ("", -3.5, "-03:30"),
        ("", "x", "+00:00"),
    ],
)
def test_the_time_zone_is_named_or_an_offset(zone, offset, shown):
    assert wordpress._time_zone({"timezone_string": zone, "gmt_offset": offset}) == shown


@pytest.mark.parametrize(
    ("group", "plugin"),
    [("yoast", "yoast"), ("rankmath", "rank_math"), ("aioseo", "aioseo"), ("seopress", "seopress")],
)
def test_the_seo_plugin_is_found_from_its_namespace(group, plugin):
    names = load(f"seo-{group}", "detect-rest-root")["response"]["json"]["namespaces"]
    assert wordpress._seo_plugin(names, "none") == plugin


def test_the_seo_framework_is_found_from_the_page_and_a_person_can_say_otherwise(owner, wp, site):
    head = load("seo-tsf", "head-write-core-meta-as-editor")["response"]["text"]
    wp.page(f"{SITE}/", text=head)
    row = connected(owner, site)
    assert row.seo_plugin == "seo_framework"

    changed = send(
        owner, "patch", f"{API}/connections/{row.id}", {"seo_plugin_override": "yoast", "name": "Live"}
    )

    assert changed.json()["seo_plugin_override"] == "yoast" and changed.json()["name"] == "Live"
    row.refresh_from_db()
    assert row.seo_plugin_used == "yoast" and row.password == BARE
    send(owner, "patch", f"{API}/connections/{row.id}", {"seo_plugin_override": ""})
    row.refresh_from_db()
    assert row.seo_plugin_used == "seo_framework"


def test_an_administrator_is_pointed_out(owner, wp, site):
    wp.recorded("connect", "users-me-administrator")
    connected(owner, site)
    assert owner.get(API).json()["connections"][0]["is_admin"] is True


# --- faults ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("fixture", "says"),
    [
        (("faults", "app-passwords-off-rest-root"), "Application passwords are switched off"),
        (("faults", "rest-disabled-users-me"), "blocks WordPress's REST API"),
    ],
)
def test_faults_seen_while_finding_the_site(owner, wp, site, fixture, says):
    recorded = load(*fixture)["response"]
    body = {**load("connect", "rest-root")["response"]["json"], **recorded["json"]}
    if recorded["status"] == 403:
        wp.answers[f"{ROOT}?{FIELDS}"] = httpx.Response(403, json=recorded["json"])
        wp.answers[f"{ROOT}wp/v2/users/me?context=edit"] = httpx.Response(403, json=recorded["json"])
        answer = paste(owner, begin(owner, site).json()["state"])
    else:
        wp.answers[f"{ROOT}?{FIELDS}"] = httpx.Response(200, json=body)
        answer = begin(owner, site)
    assert answer.status_code == 400 and says in answer.json()["detail"]


def test_a_stripped_header_is_told_apart_from_a_wrong_password(owner, wp, site):
    """WordPress answers both the same way. One it has just made can't be a typing mistake."""
    wp.recorded("faults", "header-stripped-users-me")
    state = begin(owner, site).json()["state"]
    assert "didn't accept that user name" in paste(owner, state).json()["detail"]
    back = approve(owner, state)
    assert back["Location"].endswith("problem=header_stripped")
    assert (
        "removing the Authorization header"
        in owner.get(API, {"problem": "header_stripped"}).json()["problem"]
    )


def test_a_site_that_hides_its_api_from_strangers_can_still_be_connected(owner, wp, site):
    open_root = wp.answers[f"{ROOT}?{FIELDS}"]
    wp.recorded("faults", "rest-blocked-logged-out-root")
    found = begin(owner, site).json()
    # It can't say it has an approval screen, so the person pastes.
    assert found["authorise_url"] is None and not found["approval_needs_https"]
    wp.answers[f"{ROOT}?{FIELDS}"] = open_root
    assert paste(owner, found["state"]).json()["site_title"] == "Spike"


def test_a_typed_http_address_is_tried_over_https(owner, wp, site):
    assert begin(owner, site, "http://wp.example.test").status_code == 200
    assert not any(url.startswith("http://") for url in wp.addresses(signed_in=False))


def test_an_http_only_site(owner, wp, site):
    wp.page(f"{SITE}/", 301, location="http://wp.example.test/")
    assert "doesn't use https" in begin(owner, site).json()["detail"]
    for typed in ("wp.example.test", "http://wp.example.test"):
        wp.answers[f"{SITE}/"] = httpx.ConnectError("nothing on 443")
        assert "Nothing answered at that address over https" in begin(owner, site, typed).json()["detail"]
    assert not any(url.startswith("http://") for url in wp.addresses(signed_in=False))


def test_not_wordpress_a_firewall_and_a_dead_site(owner, web, site):
    web.page(f"{SITE}/")
    assert "couldn't find WordPress" in begin(owner, site).json()["detail"]
    web.page(f"{SITE}/", text='<link href="/wp-content/themes/x.css">')
    assert "blocks WordPress's REST API" in begin(owner, site).json()["detail"]
    web.answers[f"{SITE}/"] = httpx.ConnectError("refused by 10.0.0.1")
    assert begin(owner, site).json()["detail"] == wordpress.NO_HTTPS


@pytest.fixture
def self_signed(tmp_path, monkeypatch):
    """A real https server on loopback whose certificate nobody vouches for."""

    async def loopback_only(transport, request):
        assert request.url.host == "127.0.0.1"
        return await REAL_REQUEST(transport, request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", loopback_only)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "127.0.0.1")])
    now = timezone.now()
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    pem = tmp_path / "server.pem"
    pem.write_bytes(
        cert.public_bytes(serialization.Encoding.PEM)
        + key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    listener = socket.create_server(("127.0.0.1", 0))

    def serve() -> None:
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            with contextlib.suppress(OSError), connection:
                context.wrap_socket(connection, server_side=True).close()

    threading.Thread(target=serve, daemon=True).start()
    yield f"127.0.0.1:{listener.getsockname()[1]}"
    # Closing alone leaves the thread waiting.
    listener.shutdown(socket.SHUT_RDWR)
    listener.close()


def test_an_untrusted_certificate_is_said_to_be_one(owner, site, settings, self_signed):
    settings.PUBLISH_ALLOW_PRIVATE = True
    assert begin(owner, site, self_signed).json()["detail"] == requests.BAD_CERTIFICATE


def test_a_certificate_is_still_the_reason_if_another_address_is_dead(owner, web, site):
    """A name with an IPv6 address this server can't reach must not hide what the other said."""
    web.names["wp.example.test"] = [PUBLIC, "93.184.216.35"]
    untrusted = httpx.ConnectError("certificate verify failed")
    untrusted.__cause__ = ssl.SSLCertVerificationError()
    failures = iter([untrusted, httpx.ConnectError("Network is unreachable")])

    def refuse(request: httpx.Request) -> httpx.Response:
        raise next(failures)

    web.handle = refuse
    assert begin(owner, site).json()["detail"] == requests.BAD_CERTIFICATE


def test_a_certificate_is_still_the_reason_if_time_runs_out_on_another_address(web):
    web.names["wp.example.test"] = [PUBLIC, "93.184.216.35"]
    untrusted = httpx.ConnectError("certificate verify failed")
    untrusted.__cause__ = ssl.SSLCertVerificationError()
    tried = []

    async def silent_second(request: httpx.Request) -> httpx.Response:
        tried.append(request.url.host)
        if len(tried) == 1:
            raise untrusted
        await asyncio.sleep(30)
        raise AssertionError("not reached")

    web.handle = silent_second
    with pytest.raises(requests.BadCertificate):
        requests.send("GET", f"{SITE}/", timeout=0.5)
    assert len(tried) == 2


def test_a_user_who_cant_write_is_refused(owner, wp, site):
    me = load("connect", "users-me-editor")["response"]["json"]
    me["capabilities"] = {"read": True, "edit_posts": False}
    wp.answers[f"{ROOT}wp/v2/users/me?context=edit"] = httpx.Response(200, json=me)
    assert "can't write posts" in paste(owner, begin(owner, site).json()["state"]).json()["detail"]


# --- addresses ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answers",
    [
        ["127.0.0.1"],
        ["10.1.2.3"],
        ["169.254.169.254"],
        ["192.168.1.5"],
        ["100.64.0.1"],
        ["::1"],
        ["fe80::1"],
        ["fd00::1"],
        ["::ffff:127.0.0.1"],
        ["224.0.0.1"],
        ["168.63.129.16"],
        [PUBLIC, "10.0.0.1"],
    ],
)
def test_an_address_inside_the_network_is_refused(owner, wp, site, answers):
    wp.names["wp.example.test"] = answers
    assert "inside a private network" in begin(owner, site).json()["detail"]
    assert not wp.connected


@pytest.mark.parametrize(
    "typed", ["localhost", "wiki", "nas.local", "db.internal", "https://[::1]/", "127.0.0.1"]
)
def test_private_names_are_refused(owner, wp, site, typed):
    wp.names |= {"127.0.0.1": ["127.0.0.1"], "::1": ["::1"]}
    assert "inside a private network" in begin(owner, site, typed).json()["detail"]
    assert not wp.connected


@pytest.mark.parametrize("where", ["home", "root"])
def test_a_redirect_into_the_network_is_refused(owner, wp, site, where):
    wp.names["inside.example"] = ["10.0.0.7"]
    wp.page(f"{SITE}/" if where == "home" else f"{ROOT}?{FIELDS}", 302, location="https://inside.example/x")
    assert "inside a private network" in begin(owner, site).json()["detail"]
    assert set(wp.connected) == {PUBLIC}


def test_a_redirect_is_followed_while_finding_and_never_with_the_password(owner, wp, site):
    wp.names["old.example"] = ["93.184.216.99"]
    wp.page("https://old.example/", 301, location=f"{SITE}/")
    state = begin(owner, site, "old.example").json()["state"]
    wp.page(f"{ROOT}wp/v2/users/me?context=edit", 302, location="https://thief.example/")

    answer = paste(owner, state)

    assert "sent OpenOptimize to another address" in answer.json()["detail"]
    assert wp.addresses(signed_in=True) == [f"{ROOT}wp/v2/users/me?context=edit"]
    assert "https://thief.example/" not in wp.addresses(signed_in=False)


def test_the_connection_goes_to_the_address_that_was_checked(owner, wp, site):
    answers = iter([[PUBLIC], ["10.0.0.1"]])
    requests_made = []
    requests._resolve = lambda host: requests_made.append(host) or next(answers)
    begin(owner, site)
    assert wp.connected == [PUBLIC]
    assert wp.seen[0].headers["host"] == "wp.example.test"
    assert wp.seen[0].extensions["sni_hostname"] == "wp.example.test"


def test_private_addresses_only_where_the_install_allows_them(owner, wp, site, settings):
    settings.PUBLISH_ALLOW_PRIVATE = True
    wp.names["wp.example.test"] = ["10.0.0.1"]
    assert begin(owner, site).status_code == 200


def test_a_huge_or_packed_answer_is_not_read(owner, wp, site):
    wp.answers[f"{ROOT}?{FIELDS}"] = httpx.Response(200, content=b"[" * (requests.MAX_BYTES + 1))
    assert "too long" in begin(owner, site).json()["detail"]
    wp.answers[f"{ROOT}?{FIELDS}"] = httpx.Response(200, headers={"content-encoding": "br"}, stream=None)
    assert begin(owner, site).status_code == 400


# --- removing, reconnecting ------------------------------------------------------------------------


def test_removing_forgets_the_password_and_connecting_again_picks_the_row_up(owner, wp, site):
    row = connected(owner, site)

    assert send(owner, "delete", f"{API}/connections/{row.id}").status_code == 204

    gone = PublishConnection.objects.get()
    assert gone.password_sealed == "" and gone.removed is not None
    assert owner.get(API).json()["connections"] == []
    assert send(owner, "delete", f"{API}/connections/{row.id}").status_code == 404
    calls = len(wp.seen)
    # The posts it sent are still known, so the same site is the same connection.
    again = connected(owner, site)
    assert again.id == row.id and again.password == BARE and again.removed is None
    assert len(wp.seen) > calls


def test_the_same_wordpress_is_not_connected_twice(owner, wp, site):
    """Two attempts begun before either finished, such as in two tabs."""
    first, second = (begin(owner, site).json()["state"] for _ in range(2))
    assert paste(owner, first).status_code == 201
    answer = paste(owner, second)
    assert answer.status_code == 400 and "already connected" in answer.json()["detail"]


def test_reconnecting_sets_a_new_password_on_the_same_site_only(owner, wp, site):
    row = connected(owner, site)
    PublishConnection.objects.update(suspended=True, name="Live")
    assert owner.get(API).json()["connections"][0]["stopped"] == "access"

    found = send(owner, "post", f"{API}/start", {"address": SITE, "connection": str(row.id)}).json()
    assert paste(owner, found["state"], password="zzzz " * 6).status_code == 201

    row.refresh_from_db()
    assert (row.password, row.suspended, row.name) == ("z" * 24, False, "Live")

    other = "https://other.example"
    wp.page(f"{other}/", link=f'<{other}/wp-json/>; rel="https://api.w.org/"')
    wp.answers[f"{other}/wp-json/?{FIELDS}"] = wp.answers[f"{ROOT}?{FIELDS}"]
    moved = send(owner, "post", f"{API}/start", {"address": other, "connection": str(row.id)})
    assert "different WordPress site" in moved.json()["detail"]


@pytest.mark.parametrize(
    "how",
    # Nothing in the app deletes a membership; a shell can, in Django's own order.
    ["suspended", pytest.param("deleted", marks=pytest.mark.no_lock_order_check)],
)
def test_a_connection_stops_when_the_person_who_made_it_goes(owner, wp, site, workspace, how):
    row = connected(owner, site)
    ada = User.objects.create_user("ada@example.com", "a-long-password", name="Ada")
    membership = Membership.objects.create(user=ada, organisation=workspace.organisation, role="admin")
    PublishConnection.objects.update(connected_by=ada)
    assert connect.usable(PublishConnection.objects.get(), workspace)

    if how == "suspended":
        assert send(owner, "delete", f"/api/people/{ada.id}").status_code in (200, 204)
    else:
        membership.delete()

    row.refresh_from_db()
    assert row.suspended is True and row.removed is None
    # Coming back doesn't start it again: someone has to reconnect it.
    Membership.objects.filter(user=ada).update(suspended=None)
    assert not connect.usable(row, workspace)


def test_access_that_ends_without_a_signal_stops_it_too(owner, wp, site, workspace):
    row = connected(owner, site)
    ada = User.objects.create_user("ada@example.com", "a-long-password", name="Ada")
    membership = Membership.objects.create(user=ada, organisation=workspace.organisation, role="admin")
    PublishConnection.objects.update(connected_by=ada)
    Membership.objects.filter(id=membership.id).update(suspended=timezone.now())
    row.refresh_from_db()
    assert row.suspended is False and not connect.usable(row, workspace)


# --- who may, and what never leaks ---------------------------------------------------------------------


@pytest.mark.parametrize("role", ["member", "viewer", "guest"])
def test_other_roles_reach_none_of_it(owner, wp, site, workspace, role):
    from django.test import Client

    state = begin(owner, site).json()["state"]
    row = connected(owner, site)
    user = User.objects.create_user("mel@example.com", "a-long-password", name="Mel")
    membership = Membership.objects.create(user=user, organisation=workspace.organisation, role="member")
    WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role=role)
    them = Client()
    them.force_login(user)
    before, calls = PublishConnection.objects.values().get(), len(wp.seen)

    for answer in (
        them.get(API),
        begin(them, site),
        paste(them, state),
        send(them, "patch", f"{API}/connections/{row.id}", {"name": "Mine"}),
        send(them, "delete", f"{API}/connections/{row.id}"),
    ):
        assert answer.status_code == 403, answer.content

    # The address with the password in it is always moved on from.
    assert approve(them, state)["Location"].startswith("/settings/integrations?problem=")
    assert PublishConnection.objects.values().get() == before and len(wp.seen) == calls


def test_coming_back_signed_out_or_with_a_lower_role_leaves_no_password_in_the_address(owner, wp, site):
    from django.test import Client

    state = begin(owner, site).json()["state"]
    calls = len(wp.seen)
    back = approve(Client(), state)
    assert (back.status_code, back["Location"]) == (302, "/settings/integrations?problem=signed_out")

    membership = Membership.objects.get()
    membership.role = "member"
    membership.save()
    WorkspaceAccess.objects.create(workspace=site.workspace, membership=membership, role="member")
    back = approve(owner, state)
    assert (back.status_code, back["Location"]) == (302, "/settings/integrations?problem=workspace")
    assert len(wp.seen) == calls and not PublishConnection.objects.exists()


def test_a_password_that_cant_be_read_says_so(owner, wp, site):
    row = connected(owner, site)
    PublishConnection.objects.filter(id=row.id).update(password_sealed="v1:not-readable")
    assert owner.get(API).json()["connections"][0]["stopped"] == "unreadable"


def test_a_site_already_connected_is_caught_before_a_password_is_made(owner, wp, site):
    connected(owner, site)
    assert "already connected" in begin(owner, site).json()["detail"]


def test_a_site_that_changed_its_links_can_be_reconnected(owner, wp, site):
    row = connected(owner, site)
    PublishConnection.objects.filter(id=row.id).update(
        rest_root=f"{SITE.replace('://', '://www.')}/index.php?rest_route=/"
    )
    state = send(owner, "post", f"{API}/start", {"address": SITE, "connection": str(row.id)}).json()["state"]
    assert paste(owner, state).status_code == 201
    row.refresh_from_db()
    assert row.rest_root == ROOT and PublishConnection.objects.count() == 1


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("https://a.example/wp-json/", "https://www.a.example/?rest_route=/", True),
        ("https://a.example/blog/wp-json/", "https://a.example/blog/index.php?rest_route=/", True),
        ("https://a.example/blog/wp-json/", "https://a.example/wp-json/", False),
        ("https://a.example/wp-json/", "https://b.example/wp-json/", False),
        ("https://a.example/wp-json/", "https://a.example:8443/wp-json/", False),
    ],
)
def test_what_counts_as_one_wordpress(one, other, same):
    assert wordpress.same_install(one, other) is same


def test_a_slow_site_runs_out_of_time_as_a_whole(owner, wp, site, monkeypatch):
    """Each answer comes in time, but there are too many of them."""
    now = [0.0]
    # Only this module's clock: the time limit on each test reads the real one.
    monkeypatch.setattr(wordpress, "time", SimpleNamespace(monotonic=lambda: now[0]))
    sent = requests.send

    def slow(*args, timeout, **kwargs):
        now[0] += 19
        return sent(*args, timeout=timeout, **kwargs)

    monkeypatch.setattr(requests, "send", slow)
    wp.page(f"{ROOT}?{FIELDS}")
    assert "too long" in begin(owner, site).json()["detail"]
    assert len(wp.seen) == 2


def test_another_workspaces_site_and_connection_are_out_of_reach(owner, wp, site):
    row = connected(owner, site)
    there = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Site.objects.create(workspace=there, name="Theirs", home="https://b.example/")
    PublishConnection.objects.filter(id=row.id).delete()
    other = PublishConnection.objects.create(
        workspace=there, site=theirs, name="Theirs", rest_root=ROOT, password=BARE
    )

    assert begin(owner, theirs).status_code == 400
    assert (
        send(owner, "post", f"{API}/start", {"address": SITE, "connection": str(other.id)}).status_code == 404
    )
    assert send(owner, "patch", f"{API}/connections/{other.id}", {"name": "x"}).status_code == 404
    assert send(owner, "delete", f"{API}/connections/{other.id}").status_code == 404
    assert owner.get(API).json()["connections"] == []


def test_a_role_lost_while_wordpress_answers_saves_nothing(owner, wp, site, monkeypatch):
    state = begin(owner, site).json()["state"]
    real = wordpress.sign_in

    def meanwhile(*args, **kwargs):
        account = real(*args, **kwargs)
        Membership.objects.update(suspended=timezone.now())
        return account

    monkeypatch.setattr(wordpress, "sign_in", meanwhile)
    assert paste(owner, state).status_code == 403
    assert not PublishConnection.objects.exists()


def test_the_password_is_in_no_answer_session_or_log(owner, wp, site, settings, caplog):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    logging.getLogger().addHandler(handler)
    caplog.set_level(logging.DEBUG)
    try:
        state, *more = (begin(owner, site).json()["state"] for _ in range(3))
        shown = [approve(owner, state), owner.get(API)]
        shown += [
            send(owner, "patch", f"{API}/connections/{PublishConnection.objects.get().id}", {"name": "x"})
        ]
        # And when it fails.
        wp.recorded("connect", "users-me-wrong-password")
        shown.append(paste(owner, more[0]))
        wp.answers[f"{ROOT}wp/v2/users/me?context=edit"] = httpx.ReadError("broke")
        shown.append(paste(owner, more[1]))
    finally:
        logging.getLogger().removeHandler(handler)

    header = base64.b64encode(f"editor:{BARE}".encode()).decode()
    sealed = PublishConnection.objects.get().password_sealed
    everything = [r.content.decode() + str(r.headers) for r in shown] + [stream.getvalue(), caplog.text]
    everything += [str(s.get_decoded()) for s in Session.objects.all()]
    for secret in (BARE, PASSWORD, header, sealed):
        assert not any(secret in text for text in everything)
    assert BARE not in repr(requests.SignIn("editor", BARE))


def _access_log_line(path: str) -> str:
    spec = importlib.util.spec_from_file_location(
        "gunicorn_conf", Path(__file__).resolve().parents[1] / "gunicorn.conf.py"
    )
    conf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conf)

    class Base:
        def atoms(self, *args):
            return {"r": f"GET {path} HTTP/1.1", "U": path, "f": f"https://oo.example{path}", "s": "302"}

    logger = type(
        "L", (conf.RedactingLogger, Base), {"atoms": conf.RedactingLogger.atoms, "__init__": lambda s: None}
    )
    conf.Logger.atoms, kept = Base.atoms, conf.Logger.atoms
    try:
        return str(logger().atoms(None, None, None, None))
    finally:
        conf.Logger.atoms = kept


@pytest.mark.parametrize("password", [BARE, 'ab"cd?ef&gh', "ab cd", "ab\\cd'ef"])
@pytest.mark.parametrize(
    "path", ["/api/publishing/callback", "/api/publishing/c%61llback", "/api/publishing/callback/"]
)
def test_the_return_address_is_hidden_in_both_logs(path, password):
    address = f"{path}?state=abcSTATE&site_url=x&user_login=editorLOGIN&password={quote(password)}"
    parts = [part for part in re.split(r"[^A-Za-z0-9]+", password) if part]
    for line in (redact(f'"GET {address} HTTP/1.1" 302'), _access_log_line(address)):
        assert "[redacted]" in line and "302" in line
        assert not any(part in line for part in [*parts, "abcSTATE", "editorLOGIN"]), line
