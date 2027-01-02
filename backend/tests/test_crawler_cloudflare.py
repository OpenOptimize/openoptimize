"""Putting the Worker on a site with a person's Cloudflare token (decision 0240). Cloudflare is made up
here, with only what its reference says it answers. No token is real and nothing leaves this computer."""

import base64
import io
import json
import logging
import re
import zipfile
from datetime import timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from django.apps import apps
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from accounts.models import Membership
from config.redact import redact
from crawlers import connecting
from crawlers.cloudflare import FAIL_OPEN
from crawlers.connecting import Place, overlaps, place, worker_name
from crawlers.models import CrawlerLog
from sites.models import Site

from .helpers import send
from .test_site_pages import make_site

pytestmark = pytest.mark.django_db(transaction=True)

TOKEN = "made-up-token-0123456789-ABCDEFGHIJKLMNOP"
INSTALL = "https://seo.example.net"
THEIRS = {"id": "their-route", "pattern": "www.example.com/*", "script": "their-worker"}


class Fake:
    """A Cloudflare account with one domain. `fails` has what to answer instead, for each step."""

    def __init__(self) -> None:
        self.zones = [self.zone("example.com")]
        self.records = {"www.example.com": [{"type": "A", "proxied": True, "content": "192.0.2.1"}]}
        self.routes: list[dict] = []
        self.domains: list[dict] = []
        self.workers: dict[str, dict] = {}
        self.code: dict[str, str] = {}
        self.fails: dict[tuple[str, str], object] = {}
        # Whether a route's setting for the daily limit is in Cloudflare's answers at all.
        self.says_fail_open = True
        # Whether a new route may be given that setting, and whether it is then kept.
        self.takes_fail_open = self.keeps_fail_open = True
        # How many there are in all of a kind of thing, when a list has only some.
        self.totals: dict[str, int] = {}
        self.calls: list[tuple[str, str]] = []
        self.made = 0

    @staticmethod
    def zone(name: str, **more) -> dict:
        return {"id": f"zone-{name.replace('.', '-')}", "name": name, "status": "active", "paused": False,
                "account": {"id": "account1"}, **more}  # fmt: skip

    def theirs(self) -> str:
        """What in the account isn't ours."""
        workers = {n: w for n, w in self.workers.items() if not n.startswith(connecting.STARTS)}
        routes = [r for r in self.routes if not str(r.get("script")).startswith(connecting.STARTS)]
        return json.dumps([workers, routes, self.domains, self.records])

    def changes(self) -> list[tuple[str, str]]:
        return [c for c in self.calls if c[0] != "GET"]

    def answer(self, request: httpx.Request) -> httpx.Response:
        assert request.url.scheme == "https" and request.url.host == "api.cloudflare.com"
        assert request.headers["Authorization"] == f"Bearer {TOKEN}"
        assert TOKEN not in str(request.url)
        path = request.url.path.removeprefix("/client/v4")
        kind = next(
            k
            for k in ("verify", "dns_records", "routes", "domains", "versions", "workers/workers", "zones")
            if k in path
        )
        self.calls.append((request.method, path))
        failing = self.fails.get((request.method, kind))
        after = isinstance(failing, tuple)
        if after:
            failing = failing[0]
        if failing is not None and not after:
            return self._fail(failing)
        query = {k: v[0] for k, v in parse_qs(request.url.query.decode()).items()}
        body = json.loads(request.read() or b"null")
        done = getattr(self, "on_" + kind.split("/")[0])(request.method, path, query, body)
        if after:
            return self._fail(failing)
        if isinstance(done, httpx.Response):
            return done
        said = {"success": True, "errors": [], "messages": [], "result": done}
        if kind in self.totals:
            said["result_info"] = {"page": 1, "count": len(done), "total_count": self.totals[kind]}
        return httpx.Response(200, json=said)

    def _fail(self, failing) -> httpx.Response:
        if isinstance(failing, Exception):
            raise failing
        return self.no(failing)

    @staticmethod
    def no(status: int, code: int = 10000) -> httpx.Response:
        # As if Cloudflare quoted what it was sent.
        errors = [{"code": code, "message": f"Not with {TOKEN}"}]
        return httpx.Response(
            status, json={"success": False, "errors": errors, "messages": [], "result": None}
        )

    def on_verify(self, *_):
        return {"id": "x", "status": "active"}

    def on_zones(self, _method, _path, query, _body):
        return [z for z in self.zones if z["name"] == query["name"]]

    def on_dns_records(self, _method, _path, query, _body):
        return self.records.get(query["name"], [])

    def on_domains(self, _method, _path, query, _body):
        return [d for d in self.domains if d["hostname"] == query["hostname"]]

    def _shown(self, route: dict) -> dict:
        return route if self.says_fail_open else {k: v for k, v in route.items() if k != FAIL_OPEN}

    def on_routes(self, method, path, _query, body):
        at = path.rpartition("/")[2]
        found = next((r for r in self.routes if r["id"] == at), None)
        if method == "GET":
            return [self._shown(r) for r in self.routes] if at == "routes" else self._shown(found)
        if method == "POST":
            if any(r["pattern"] == body["pattern"] for r in self.routes):
                return self.no(409, 10020)
            assert set(body) - {FAIL_OPEN} == {"pattern", "script"}
            if FAIL_OPEN in body and not self.takes_fail_open:
                return self.no(400)
            assert self.code.get(body["script"]), "a route to a Worker with nothing in it"
            self.made += 1
            kept = self.keeps_fail_open and body.pop(FAIL_OPEN, False)
            self.routes.append({"id": f"route{self.made}", **body, FAIL_OPEN: kept})
            return self._shown(self.routes[-1])
        if method == "PUT":
            found.update(body)
            return self._shown(found)
        self.routes.remove(found)
        return {"id": at}

    def _worker(self, at: str) -> dict | None:
        return next((w for w in self.workers.values() if at in (w["id"], w["name"])), None)

    def on_workers(self, method, path, _query, body):
        at = path.rpartition("/")[2]
        if method == "POST":
            if body["name"] in self.workers:
                return self.no(409)
            self.workers[body["name"]] = {"id": f"id-{body['name']}", **body}
            return self.workers[body["name"]]
        found = self._worker(at)
        if found is None:
            return self.no(404, 10007)
        if method == "DELETE":
            del self.workers[found["name"]]
            return None
        return found

    def on_versions(self, _method, path, query, body):
        assert query == {"deploy": "true"}
        (module,) = body["modules"]
        assert module["name"] == body["main_module"]
        worker = self._worker(path.split("/")[-2])
        self.code[worker["name"]] = base64.b64decode(module["content_base64"]).decode()
        return {"id": "version1"}


@pytest.fixture
def fake(monkeypatch) -> Fake:
    made = Fake()
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", lambda _self, request: made.answer(request))
    return made


@pytest.fixture(autouse=True)
def install(settings):
    settings.CSRF_TRUSTED_ORIGINS = [INSTALL]
    settings.DEBUG = False
    settings.CLOUDFLARE_TRIES_PER_SITE = 0


@pytest.fixture
def site(owner) -> dict:
    return make_site(owner, home="https://www.example.com/")


def connect(client, site: dict, token: object = TOKEN, tail: str = ""):
    return send(client, "post", f"/api/sites/{site['id']}/crawler-log/cloudflare{tail}", {"token": token})


def log_of(site: dict) -> CrawlerLog:
    return CrawlerLog.objects.get(site_id=site["id"])


def refused(response, status: int, *words: str) -> str:
    assert response.status_code == status, response.content
    said = response.json()["detail"]
    for word in words:
        assert word in said, said
    assert TOKEN not in response.content.decode()
    return said


def everything_stored() -> str:
    """Every row of every table, as Postgres writes it."""
    found = []
    with connection.cursor() as cursor:
        for model in apps.get_models(include_auto_created=True):
            cursor.execute(f'SELECT t::text FROM "{model._meta.db_table}" t')
            found += [row[0] or "" for row in cursor.fetchall()]
    return "\n".join(found)


# --- it works ---------------------------------------------------------------------------------


def test_the_worker_and_its_route_are_put_there(owner, site, fake):
    answer = connect(owner, site)
    assert answer.status_code == 200, answer.content
    said = answer.json()
    log = log_of(site)
    (name,) = fake.workers
    assert name == worker_name(Site.objects.get(id=site["id"]), INSTALL)
    assert re.fullmatch(r"[a-z0-9_][a-z0-9-_]*", name) and len(name) <= 63
    assert fake.workers[name]["tags"] == [connecting.TAG]
    assert fake.workers[name]["subdomain"] == {"enabled": False, "previews_enabled": False}
    assert f"{INSTALL}/api/crawler-logs/{log.id}" in fake.code[name] and log.secret() in fake.code[name]
    assert fake.routes == [{"id": "route1", "pattern": "www.example.com/*", "script": name, FAIL_OPEN: True}]
    shown = said["log"]["cloudflare"]
    assert shown["zone"] == "example.com" and shown["worker"] == name and shown["fail_open"] is True
    assert shown["routes"] == ["www.example.com/*"]
    assert said["log"]["on"] and said["note"] == ""
    assert log.cloudflare_busy is None


def test_connecting_again_updates_the_same_worker(owner, site, fake):
    assert connect(owner, site).status_code == 200
    first = log_of(site).secret()
    assert send(owner, "post", f"/api/sites/{site['id']}/crawler-log/secret").status_code == 200
    fake.calls.clear()
    assert connect(owner, site).status_code == 200
    (code,) = fake.code.values()
    assert log_of(site).secret() in code and first not in code
    assert len(fake.workers) == len(fake.routes) == 1
    assert [(m, p.rpartition("/")[2]) for m, p in fake.changes()] == [("POST", "versions")]


def test_an_address_there_already_is_kept(owner, site, fake):
    secret = send(owner, "post", f"/api/sites/{site['id']}/crawler-log").json()["secret"]
    assert connect(owner, site).json()["log"]["secret"] == secret
    fake.fails["POST", "versions"] = 500
    refused(connect(owner, site), 502)
    assert log_of(site).secret() == secret


def test_a_limit_cloudflare_says_nothing_about_is_said_to_be_unknown(owner, site, fake):
    fake.says_fail_open = False
    assert connect(owner, site).json()["log"]["cloudflare"]["fail_open"] is False
    assert not [c for c in fake.calls if c[0] == "PUT"]


@pytest.mark.parametrize("failing", [403, 500, httpx.ReadTimeout("x")])
def test_the_limit_not_being_set_undoes_nothing(owner, site, fake, failing):
    fake.keeps_fail_open = False
    fake.fails["PUT", "routes"] = failing
    assert connect(owner, site).json()["log"]["cloudflare"]["fail_open"] is False
    assert len(fake.routes) == 1


@pytest.mark.parametrize(
    "home,zones,records,routes",
    [
        ("https://example.com/", ["example.com"], "example.com", ["example.com/*"]),
        ("https://a.b.example.com/", ["example.com", "b.example.com"],
         "*.b.example.com", ["a.b.example.com/*"]),
        ("https://www.example.com/au/", ["example.com"], "*.example.com", ["www.example.com/au/*"]),
        ("https://www.example.com/blog", ["example.com"], "www.example.com", ["www.example.com/blog*"]),
    ],
)  # fmt: skip
def test_the_longest_domain_and_the_sites_own_paths_are_used(owner, fake, home, zones, records, routes):
    site = make_site(owner, home=home)
    fake.zones = [fake.zone(z) for z in zones]
    fake.records = {records: [{"type": "CNAME", "proxied": True, "content": "x.example.org"}]}
    said = connect(owner, site).json()
    assert said["log"]["cloudflare"]["routes"] == routes == [r["pattern"] for r in fake.routes]
    assert said["log"]["cloudflare"]["zone"] == max(zones, key=len) and said["note"] == ""


def test_each_part_a_site_covers_gets_a_route(owner, fake):
    scopes = [
        {"host": "www.example.com", "path": p, "kind": "include"} for p in ("/au/", "/nz/", "/au/blog/")
    ]
    scopes.append({"host": "other.example.com", "path": "/", "kind": "include"})
    site = make_site(owner, home="https://www.example.com/au/", scopes=scopes)
    assert connect(owner, site).json()["log"]["cloudflare"]["routes"] == [
        "www.example.com/au/*",
        "www.example.com/nz/*",
    ]


@pytest.mark.parametrize("why", [403, "none"])
def test_a_record_that_cant_be_seen_is_said(owner, site, fake, why):
    if why == "none":
        fake.records = {}
    else:
        fake.fails["GET", "dns_records"] = why
    assert "couldn’t check" in connect(owner, site).json()["note"]
    assert len(fake.routes) == 1


def test_a_token_that_cant_read_dns_says_pages_wasnt_checked_either(owner, site, fake):
    fake.fails["GET", "dns_records"] = 403
    assert "Cloudflare Pages" in connect(owner, site).json()["note"]


def test_a_new_route_is_made_to_fail_open_in_one_step(owner, site, fake):
    assert connect(owner, site).json()["log"]["cloudflare"]["fail_open"] is True
    assert [m for m, p in fake.calls if "/routes" in p] == ["GET", "POST"]


def test_a_route_refused_with_that_setting_is_tried_once_without(owner, site, fake):
    fake.takes_fail_open = fake.says_fail_open = False
    assert connect(owner, site).json()["log"]["cloudflare"]["fail_open"] is False
    assert [m for m, p in fake.calls if "/routes" in p] == ["GET", "POST", "POST", "GET"]
    assert len(fake.routes) == 1


@pytest.mark.parametrize("failing,posts", [(403, 1), (409, 1), (429, 1), (500, 1), (400, 2)])
def test_only_a_plain_refusal_is_tried_again(owner, site, fake, failing, posts):
    fake.fails["POST", "routes"] = failing
    assert connect(owner, site).status_code >= 400
    assert len([m for m, p in fake.calls if m == "POST" and "/routes" in p]) == posts


def test_a_route_from_before_is_made_to_fail_open(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.routes[0][FAIL_OPEN] = False
    assert connect(owner, site).json()["log"]["cloudflare"]["fail_open"] is True
    assert fake.routes[0][FAIL_OPEN] is True


@pytest.mark.parametrize("kind", ["zones", "routes", "domains", "dns_records"])
def test_part_of_a_list_is_never_taken_for_all_of_it(owner, site, fake, kind):
    fake.totals[kind] = 1
    if kind in ("zones", "dns_records"):
        fake.totals[kind] = 2
    refused(connect(owner, site), 502, "only part of a list")
    assert not fake.changes()
    fake.totals = {"routes": 0, "domains": 0, "dns_records": 1}
    assert connect(owner, site).status_code == 200


# --- what is wrong is said plainly --------------------------------------------------------------


@pytest.mark.parametrize("bad", ["", "short", "two words " * 5, "ünïcode" * 5, "x" * 501])
def test_what_cant_be_a_token_is_never_sent(owner, site, fake, bad):
    refused(connect(owner, site, bad), 400, "didn’t accept this token")
    assert not fake.calls


def test_a_wrong_token_and_a_missing_permission_are_told_apart(owner, site, fake):
    fake.fails["GET", "zones"] = 403
    refused(connect(owner, site), 400, "missing a permission: Zone: Read")
    fake.fails["GET", "verify"] = 401
    refused(connect(owner, site), 400, "didn’t accept this token")
    assert not fake.changes()


@pytest.mark.parametrize(
    "step,named",
    [
        (("GET", "routes"), "Workers Routes: Edit"),
        (("POST", "routes"), "Workers Routes: Edit"),
        (("GET", "domains"), "Workers Scripts: Edit"),
        (("GET", "workers/workers"), "Workers Scripts: Edit"),
        (("POST", "workers/workers"), "Workers Scripts: Edit"),
        (("POST", "versions"), "Workers Scripts: Edit"),
    ],
)
def test_the_permission_missing_is_named_and_nothing_is_left(owner, site, fake, step, named):
    fake.fails[step] = 403
    refused(connect(owner, site), 400, named)
    assert not fake.workers and not fake.routes
    assert not log_of(site).token_hash and log_of(site).cloudflare_busy is None


def test_no_such_domain_and_one_not_in_use(owner, site, fake):
    fake.zones = [fake.zone("example.com", status="pending")]
    refused(connect(owner, site), 409, "isn’t active")
    fake.zones = [fake.zone("example.com", paused=True)]
    refused(connect(owner, site), 409, "isn’t active")
    fake.zones = []
    refused(connect(owner, site), 400, "can’t see a domain for www.example.com")
    assert not fake.changes()


def test_a_site_that_doesnt_go_through_cloudflare(owner, site, fake):
    fake.records["www.example.com"][0]["proxied"] = False
    refused(connect(owner, site), 409, "DNS only")
    assert not fake.changes()


@pytest.mark.parametrize("failing", [500, 429, httpx.ConnectError("x"), httpx.ReadTimeout("x")])
def test_cloudflare_not_answering(owner, site, fake, failing):
    fake.fails["GET", "zones"] = failing
    refused(connect(owner, site), 502, "Cloudflare")


@pytest.mark.parametrize("answer", [b"<html>", b"[]", b'{"success": true, "result": {}}', b"[" * 100_000])
def test_an_answer_that_makes_no_sense_is_never_taken_for_none(owner, site, fake, monkeypatch, answer):
    monkeypatch.setattr(fake, "on_routes", lambda *_: httpx.Response(200, content=answer))
    refused(connect(owner, site), 502, "didn’t answer")
    assert not fake.changes()


@pytest.mark.parametrize("origin", ["http://seo.example.net", "https://localhost", "https://192.168.1.5"])
def test_an_install_cloudflare_cant_reach_is_said_first(owner, site, fake, settings, origin):
    settings.CSRF_TRUSTED_ORIGINS = [origin]
    said = owner.get(f"/api/sites/{site['id']}/crawler-log").json()
    assert said["install"] == origin and said["install_public"] is False
    refused(connect(owner, site), 409, "public https address")
    assert not fake.calls


# --- what isn't ours ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "route,words",
    [
        (THEIRS, "only one Worker can run"),
        ({**THEIRS, "pattern": "*example.com/*"}, "only one Worker can run"),
        ({**THEIRS, "pattern": "https://*.example.com/shop/*"}, "only one Worker can run"),
        ({"id": "off", "pattern": "www.example.com/*"}, "run no Worker"),
        ({**THEIRS, "script": "openoptimize-crawlers-0000"}, "Another OpenOptimize"),
    ],
)
def test_a_route_that_is_taken_stops_it_before_anything(owner, site, fake, route, words):
    fake.routes = [route]
    fake.workers = {"their-worker": {"id": "w1", "name": "their-worker", "tags": []}}
    before = fake.theirs()
    refused(connect(owner, site), 409, words, route["pattern"])
    assert not fake.changes() and fake.theirs() == before
    assert not log_of(site).token_hash


def test_a_custom_domain_or_pages_stops_it(owner, site, fake):
    fake.domains = [{"id": "d1", "hostname": "www.example.com", "service": "their-app"}]
    refused(connect(owner, site), 409, "their-app", "custom domain")
    fake.domains = []
    fake.records["www.example.com"] = [{"type": "CNAME", "proxied": True, "content": "their.pages.dev"}]
    refused(connect(owner, site), 409, "Cloudflare Pages")
    assert not fake.changes()


def test_a_worker_with_our_name_and_no_tag_is_left_alone(owner, site, fake):
    name = worker_name(Site.objects.get(id=site["id"]), INSTALL)
    fake.workers[name] = {"id": "w1", "name": name, "tags": []}
    refused(connect(owner, site), 409, name, "tag")
    assert not fake.changes()


def test_routes_that_never_meet_ours_are_no_matter(owner, site, fake):
    fake.routes = [{**THEIRS, "pattern": "shop.example.com/*"}]
    before = fake.theirs()
    assert connect(owner, site).status_code == 200
    assert fake.theirs() == before and len(fake.routes) == 2


@pytest.mark.parametrize(
    "pattern,meets",
    [
        ("www.example.com/*", True), ("WWW.Example.com/*", True), ("www.example.com/au/shop/*", True),
        ("www.example.com/a*", True), ("www.example.com/nz/*", False), ("www.example.com/au/", True),
        ("www.example.com/au", False), ("www.example.com", False), ("example.com/*", False),
        ("*.example.com/*", True), ("*example.com/nz/*", False), ("*/*", True),
        ("http://www.example.com/*", True),
        ("www.example.com/AU/*", False), ("www.example.com/%61u/*", True), ("www.example.com/%6Ez/*", False),
        ("www.example.com/%2561u/*", True), ("www.example.com/%C3*", True), ("shop.example.com/%C3*", False),
    ],
)  # fmt: skip
def test_which_routes_meet(pattern, meets):
    assert overlaps(pattern, Place("www.example.com", ("/au/",))) is meets


@pytest.mark.parametrize("theirs", ["/caf%C3%A9/*", "/café/*", "/caf%c3%a9/menu", "/cafe\u0301/*"])
@pytest.mark.parametrize("path", ["/café/", "/caf%C3%A9/"])
def test_an_encoded_path_meets_the_same_one_written_out(owner, fake, path, theirs):
    site = make_site(owner, home=f"https://www.example.com{path}")
    assert place(Site.objects.get(id=site["id"])).patterns() == ["www.example.com/caf%C3%A9/*"]
    fake.routes = [{**THEIRS, "pattern": f"www.example.com{theirs}"}]
    refused(connect(owner, site), 409, "only one Worker can run")
    assert not fake.changes()


@pytest.mark.parametrize("pattern", ["/cafe*", "/caf%C3%A9*", "/cafe%CC%81/*"])
def test_an_accent_that_is_a_letter_of_its_own_hides_nothing(pattern):
    where = Place("www.example.com", ("/cafe%CC%81/",))
    assert overlaps(f"www.example.com{pattern}", where)
    assert not overlaps("www.example.com/cafes*", where)


def test_two_sites_and_two_installs_have_workers_of_their_own(owner, site):
    other = make_site(owner, name="Other", home="https://www.example.com/nz/")
    one, two = Site.objects.get(id=site["id"]), Site.objects.get(id=other["id"])
    names = {worker_name(s, o) for s in (one, two) for o in (INSTALL, "https://staging.example.net")}
    assert len(names) == 4
    assert place(two).patterns() == ["www.example.com/nz/*"]


# --- part way ---------------------------------------------------------------------------------


@pytest.mark.parametrize("step", [("POST", "workers/workers"), ("POST", "versions"), ("POST", "routes")])
@pytest.mark.parametrize(
    "failing", [500, 429, 400, httpx.ReadTimeout("x"), (httpx.ReadTimeout("x"),), (500,)]
)
def test_what_this_made_is_undone_and_nothing_else(owner, site, fake, step, failing):
    """A failing step in a tuple was done all the same, and only its answer was lost."""
    fake.routes = [{**THEIRS, "pattern": "shop.example.com/*"}]
    fake.workers = {"their-worker": {"id": "w1", "name": "their-worker", "tags": []}}
    before = fake.theirs()
    fake.fails[step] = failing
    said = refused(connect(owner, site), 502)
    assert "Still in Cloudflare" not in said
    assert fake.theirs() == before and set(fake.workers) == {"their-worker"} and len(fake.routes) == 1
    log = log_of(site)
    assert not log.token_hash and log.cloudflare_connected_at is None and log.cloudflare_busy is None


def test_a_worker_from_before_is_kept_when_a_step_fails(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.routes.clear()
    fake.fails["POST", "routes"] = 500
    refused(connect(owner, site), 502)
    assert len(fake.workers) == 1 and log_of(site).token_hash


def test_what_couldnt_be_undone_is_named(owner, site, fake):
    fake.fails["POST", "routes"] = (500,)
    fake.fails["DELETE", "routes"] = fake.fails["DELETE", "workers/workers"] = 500
    (name,) = {worker_name(Site.objects.get(id=site["id"]), INSTALL)}
    refused(connect(owner, site), 502, "the route www.example.com/*", f"the Worker {name}", "delete there")


@pytest.mark.parametrize("step", [("DELETE", "routes"), ("GET", "routes")])
def test_a_worker_is_kept_while_its_route_may_be_there(owner, site, fake, monkeypatch, step):
    """The route was made and its answer lost, and then it can't be looked up or deleted."""
    real = fake.on_routes

    def lost(method, *args):
        done = real(method, *args)
        if method == "POST":
            fake.fails[step] = 500
            return fake.no(500)
        return done

    monkeypatch.setattr(fake, "on_routes", lost)
    name = worker_name(Site.objects.get(id=site["id"]), INSTALL)
    refused(connect(owner, site), 502, "the route www.example.com/*", f"the Worker {name}", "delete there")
    assert name in fake.workers and len(fake.routes) == 1
    assert ("DELETE", f"/accounts/account1/workers/workers/id-{name}") not in fake.calls
    # Connecting again picks up what was left.
    fake.fails.clear()
    assert connect(owner, site).status_code == 200
    assert len(fake.workers) == len(fake.routes) == 1


def test_a_route_taken_while_this_goes_on(owner, site, fake, monkeypatch):
    real = fake.on_versions

    def taken(*args):
        fake.routes.append(dict(THEIRS))
        return real(*args)

    monkeypatch.setattr(fake, "on_versions", taken)
    refused(connect(owner, site), 409, "just now")
    assert fake.routes == [THEIRS] and not fake.workers


@pytest.mark.parametrize("what", ["role", "secret", "site"])
def test_what_changed_here_meanwhile_undoes_it(owner, site, fake, monkeypatch, what):
    real = fake.on_versions

    def meanwhile(*args):
        if what == "role":
            Membership.objects.update(role="member")
        elif what == "secret":
            CrawlerLog.objects.update(token_hash="another")
        else:
            assert send(owner, "delete", f"/api/sites/{site['id']}").status_code in (200, 204)
        return real(*args)

    monkeypatch.setattr(fake, "on_versions", meanwhile)
    assert connect(owner, site).status_code == {"role": 403, "secret": 409, "site": 404}[what]
    assert not fake.workers and not fake.routes


def test_something_of_ours_going_wrong_is_undone_and_said_without_its_words(
    owner, site, fake, monkeypatch, caplog
):
    def broken(*_args):
        raise RuntimeError(f"with {TOKEN}")

    monkeypatch.setattr(connecting, "_save", broken)
    refused(connect(owner, site), 500, "undone")
    assert not fake.workers and not fake.routes
    assert "RuntimeError" in caplog.text and TOKEN not in caplog.text


def test_only_one_at_a_time_and_a_dead_one_lets_go(owner, site, fake):
    assert connect(owner, site).status_code == 200
    CrawlerLog.objects.update(cloudflare_busy=timezone.now() + timedelta(minutes=1))
    refused(connect(owner, site), 409, "already changing")
    refused(connect(owner, site, tail="/remove"), 409, "already changing")
    CrawlerLog.objects.update(cloudflare_busy=timezone.now() - timedelta(seconds=1))
    assert connect(owner, site).status_code == 200


def test_tries_are_limited(owner, site, fake, settings):
    settings.CLOUDFLARE_TRIES_PER_SITE = 2
    path = f"/api/sites/{site['id']}/crawler-log/cloudflare"
    # Letting go of a Worker asks nothing of Cloudflare, so it is no try.
    assert [send(owner, "delete", path).status_code for _ in range(3)] == [200] * 3
    assert [connect(owner, site, "bad").status_code for _ in range(3)] == [400, 400, 429]
    assert send(owner, "delete", path).status_code == 200


# --- the site changing after ------------------------------------------------------------------------


def move(site: dict, *paths: str, host: str = "www.example.com") -> None:
    Site.objects.filter(id=site["id"]).update(home=f"https://{host}{paths[0]}")
    row = Site.objects.get(id=site["id"])
    row.scopes.all().delete()
    for path in paths:
        row.scopes.create(workspace_id=row.workspace_id, host=host, path=path, kind="include")


def test_a_site_moved_to_another_domain_has_to_be_removed_first(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.zones.append(fake.zone("example.org"))
    fake.records["example.org"] = [{"type": "A", "proxied": True, "content": "192.0.2.1"}]
    move(site, "/", host="example.org")
    fake.calls.clear()
    refused(connect(owner, site), 409, "still connected on example.com", "Remove from Cloudflare first")
    assert not fake.changes() and log_of(site).cloudflare_zone == "example.com"
    assert connect(owner, site, tail="/remove").status_code == 200
    assert not fake.routes and not fake.workers
    assert connect(owner, site).json()["log"]["cloudflare"]["zone"] == "example.org"


def test_an_install_that_moved_has_to_remove_it_first(owner, site, fake, settings):
    assert connect(owner, site).status_code == 200
    settings.CSRF_TRUSTED_ORIGINS = ["https://new.example.net"]
    fake.calls.clear()
    refused(connect(owner, site), 409, "at another address")
    assert not fake.changes()
    assert connect(owner, site, tail="/remove").status_code == 200
    assert connect(owner, site).status_code == 200


def test_a_domain_that_left_cloudflare_can_be_let_go_of(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.zones = []
    refused(connect(owner, site, tail="/remove"), 400, "I’ve deleted it myself")
    fake.calls.clear()
    path = f"/api/sites/{site['id']}/crawler-log/cloudflare"
    answer = send(owner, "delete", path)
    assert answer.status_code == 200 and answer.json()["log"]["cloudflare"] is None
    assert answer.json()["log"]["on"] and not fake.calls
    Membership.objects.update(role="member")
    assert send(owner, "delete", path).status_code in (403, 404)


@pytest.mark.parametrize("paths,host", [(("/au/", "/nz/"), "www.example.com"), (("/",), "blog.example.com")])
def test_routes_the_site_no_longer_covers_go_once_the_new_ones_are_in(owner, site, fake, paths, host):
    fake.records["blog.example.com"] = fake.records["www.example.com"]
    assert connect(owner, site).status_code == 200
    move(site, *paths, host=host)
    fake.calls.clear()
    said = connect(owner, site).json()
    wanted = [f"{host}{path}*" for path in paths]
    assert said["log"]["cloudflare"]["routes"] == wanted == [r["pattern"] for r in fake.routes]
    assert said["note"] == ""
    assert [m for m, p in fake.changes() if "routes" in p] == ["POST"] * len(paths) + ["DELETE"]


def test_an_old_route_that_wont_go_is_shown_and_tried_again(owner, site, fake):
    assert connect(owner, site).status_code == 200
    move(site, "/au/")
    fake.fails["DELETE", "routes"] = 500
    said = connect(owner, site).json()
    assert said["log"]["cloudflare"]["routes"] == ["www.example.com/au/*", "www.example.com/*"]
    assert "still runs on www.example.com/*" in said["note"] and len(fake.routes) == 2
    fake.fails.clear()
    assert connect(owner, site).json()["log"]["cloudflare"]["routes"] == ["www.example.com/au/*"]
    assert len(fake.routes) == 1


def test_a_failure_before_the_new_routes_are_in_keeps_the_old_one(owner, site, fake):
    assert connect(owner, site).status_code == 200
    move(site, "/au/")
    fake.fails["POST", "routes"] = 500
    refused(connect(owner, site), 502)
    assert [r["pattern"] for r in fake.routes] == ["www.example.com/*"] == log_of(site).cloudflare_routes


def test_a_route_someone_led_to_our_worker_is_left_and_said(owner, site, fake):
    assert connect(owner, site).status_code == 200
    (name,) = fake.workers
    extra = {"id": "hand", "pattern": "example.com/*", "script": name}
    fake.routes.append(extra)
    for _ in range(2):
        said = connect(owner, site).json()
        assert "also runs on example.com/*" in said["note"] and extra in fake.routes
        assert said["log"]["cloudflare"]["routes"] == ["www.example.com/*"]


# --- taking it away ------------------------------------------------------------------------------


def test_it_is_taken_out_again_and_nothing_else_is(owner, site, fake):
    fake.routes = [{**THEIRS, "pattern": "shop.example.com/*"}]
    fake.workers = {"their-worker": {"id": "w1", "name": "their-worker", "tags": []}}
    before = fake.theirs()
    assert connect(owner, site).status_code == 200
    answer = connect(owner, site, tail="/remove")
    assert answer.status_code == 200, answer.content
    assert answer.json()["log"]["cloudflare"] is None and answer.json()["log"]["on"]
    assert fake.theirs() == before and set(fake.workers) == {"their-worker"} and len(fake.routes) == 1
    refused(connect(owner, site, tail="/remove"), 409, "isn’t connected")


def test_removing_what_was_deleted_by_hand_only_forgets_it(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.workers.clear()
    fake.routes.clear()
    assert connect(owner, site, tail="/remove").json()["log"]["cloudflare"] is None


@pytest.mark.parametrize("old_first", [True, False])
@pytest.mark.parametrize("ours_in_old", [True, False])
def test_a_domain_in_two_accounts_is_looked_for_in_both(
    owner, site, fake, monkeypatch, old_first, ours_in_old
):
    assert connect(owner, site).status_code == 200
    now = fake.zones[0]
    old = {**now, "id": "zone-old", "status": "moved", "account": {"id": "account2"}}
    ours = old if ours_in_old else now
    fake.zones = [old, now] if old_first else [now, old]
    routes, workers = fake.on_routes, fake.on_workers
    monkeypatch.setattr(
        fake, "on_routes", lambda m, p, *a: routes(m, p, *a) if f"/{ours['id']}/" in p else []
    )
    monkeypatch.setattr(
        fake,
        "on_workers",
        lambda m, p, *a: workers(m, p, *a) if f"/{ours['account']['id']}/" in p else fake.no(404),
    )
    assert connect(owner, site, tail="/remove").json()["log"]["cloudflare"] is None
    assert not fake.routes and not fake.workers


def test_an_account_the_domain_has_left_says_nothing_about_the_worker(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.zones[0]["status"] = "moved"
    fake.routes.clear()
    fake.workers.clear()
    refused(connect(owner, site, tail="/remove"), 409, "account the domain is in now")
    assert log_of(site).cloudflare_worker


def test_removing_that_stops_part_way_says_what_is_left(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.fails["DELETE", "workers/workers"] = 500
    said = refused(connect(owner, site, tail="/remove"), 502, "Still in Cloudflare: the Worker")
    assert "the route" not in said
    del fake.fails["DELETE", "workers/workers"]
    assert connect(owner, site, tail="/remove").status_code == 200 and not fake.workers


def test_a_worker_someone_made_their_own_is_not_removed(owner, site, fake):
    assert connect(owner, site).status_code == 200
    next(iter(fake.workers.values()))["tags"] = []
    fake.calls.clear()
    refused(connect(owner, site, tail="/remove"), 409, "left alone")
    assert not fake.changes()


# --- who may, and where the token goes ---------------------------------------------------------------


def test_only_owners_and_admins_may(owner, site, fake):
    assert connect(owner, site).status_code == 200
    fake.calls.clear()
    Membership.objects.update(role="member")
    for tail in ("", "/remove"):
        assert connect(owner, site, tail=tail).status_code in (403, 404)
    assert not fake.calls


def test_it_needs_the_csrf_token(owner, site, fake):
    path = f"/api/sites/{site['id']}/crawler-log/cloudflare"
    answer = owner.post(path, {"token": TOKEN}, content_type="application/json")
    assert answer.status_code == 403 and not fake.calls


def test_the_token_is_in_no_row_answer_or_log(owner, site, fake, caplog, capfd):
    """However it ends, with every library's log turned up as far as it goes."""
    for name in ("", "httpx", "httpcore", "django", "django.request", "crawlers"):
        caplog.set_level(logging.DEBUG, logger=name)
    said = []
    for step, failing in (
        (("GET", "zones"), 403),
        (("POST", "routes"), 400),
        (("POST", "versions"), httpx.ConnectError(f"Bearer {TOKEN}")),
        (None, None),
    ):
        fake.fails = {step: failing} if step else {}
        said.append(connect(owner, site))
    assert said[-1].status_code == 200
    said += [connect(owner, site, [TOKEN]), connect(owner, site, {"a": TOKEN})]
    assert said[-1].status_code == 422
    stored = everything_stored()
    assert log_of(site).cloudflare_worker in stored
    said.append(connect(owner, site, tail="/remove"))
    for answer in said:
        assert TOKEN not in answer.content.decode() and TOKEN not in str(answer.headers)
    out, err = capfd.readouterr()
    for where in (stored, everything_stored(), caplog.text, out, err):
        assert TOKEN not in where


def test_the_export_says_where_it_is_and_has_no_secret(owner, site, fake):
    from django.conf import settings as now

    from briefs.models import Job

    assert connect(owner, site).status_code == 200
    log = log_of(site)
    asked = {"workspace": str(log.workspace_id)}
    made = send(owner, "post", "/api/workspace/exports", asked)
    assert made.status_code in (200, 201, 202), made.content
    now.CSRF_TRUSTED_ORIGINS = []
    call_command("runworker", "--once")
    assert not Job.objects.filter(status="failed").exists()
    answer = owner.get(f"/api/workspace/exports/{made.json()['id']}/download")
    packed = zipfile.ZipFile(io.BytesIO(b"".join(answer.streaming_content)))
    name = next(n for n in packed.namelist() if n.endswith("crawler-logs.json"))
    (row,) = json.loads(packed.read(name))
    assert row["cloudflare_zone"] == "example.com" and row["cloudflare_worker"] == log.cloudflare_worker
    whole = b"".join(packed.read(n) for n in packed.namelist()).decode(errors="replace")
    assert TOKEN not in whole and log.secret() not in whole


def test_deleting_the_site_lets_go_of_it(owner, site, fake):
    assert connect(owner, site).status_code == 200
    log = log_of(site)
    assert send(owner, "delete", f"/api/sites/{site['id']}").status_code in (200, 204)
    log.refresh_from_db()
    assert not log.cloudflare_worker and not log.cloudflare_zone and log.cloudflare_connected_at is None
    call_command("runworker", "--once")
    assert not CrawlerLog.objects.filter(id=log.id).exists()


def test_a_log_line_never_shows_what_signs_a_request_in():
    assert TOKEN not in redact(f"GET /zones Authorization: Bearer {TOKEN}")
    assert redact("The bearer of this") == "The bearer of this"
