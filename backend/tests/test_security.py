"""One pass over every route, so a new one cannot quietly skip sign-in, the CSRF
check or the workspace. See SECURITY.md and docs/decisions/0024."""

import asyncio
import importlib.util
import io
import json
import logging
import re
import sys
import types
import uuid
from pathlib import Path

import httpx
import pytest
from django.conf import settings
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext, override_settings
from django.urls import URLResolver, clear_url_caches, get_resolver, re_path, resolve
from django.urls import path as url_path
from django.utils import timezone
from django.utils.regex_helper import normalize
from ninja import NinjaAPI
from ninja.openapi.views import default_home
from ninja.operation import PathView

from accounts.models import Invite, Membership, Organisation, User, Workspace, new_link_token
from alerts.models import Alert, Destination, OwnAlert, SiteCheck
from briefs.models import Brief, Draft, DraftVersion, Folder, ShareLink, Tag, Upload
from config.middleware import POLICY
from config.redact import RedactTokens, redact
from engine import fetch
from filters.models import SiteGroup
from googledata.models import Property
from portfolio.models import SiteGroup as GroupOfSites
from portfolio.models import SiteMove
from publicapi.models import ApiToken, Webhook
from publishing.models import PublishConnection
from reports.models import FollowedSearch, SavedReport
from sharing.models import SiteLink, SiteReport
from sites.addresses import page_key
from sites.models import Page, PageUrl, Site, SitePage

from .helpers import DOC, member_of, send

pytestmark = pytest.mark.django_db(transaction=True)

# Routes that answer without a session, and why each may.
OPEN = {
    ("GET", "/api/session"),  # tells the page whether anyone is signed in
    ("POST", "/api/setup"),  # works once, before any account exists
    ("POST", "/api/login"),
    ("GET", "/api/uploads/{upload_id}/{key}"),  # the key is the proof of access (0041)
    ("GET", "/api/uploads/{upload_id}/{link_id}/{key}"),  # a key made for one live link (0041)
    (
        "GET",
        "/api/site-icons/{key}",
    ),  # a public picture, by a key only someone listing its site is given (0098)
    # Checks the session itself, and answers someone signed out with a redirect (0070).
    ("GET", "/api/google/callback"),
    ("GET", "/api/shared/{token}"),  # a share link is its own proof of access
    ("GET", "/api/shared/{token}/site-icons"),
    ("GET", "/api/shared/{token}/link-targets"),
    ("GET", "/api/shared/{token}/link-pages"),
    ("PUT", "/api/shared/{token}/draft"),
    ("POST", "/api/shared/{token}/draft/unsaved"),
    ("PUT", "/api/shared/{token}/draft/facts"),
    ("PUT", "/api/shared/{token}/draft/facts/choice"),
    ("PUT", "/api/shared/{token}/draft/facts/ignored"),
    ("PUT", "/api/shared/{token}/draft/links-skipped"),
    ("PUT", "/api/shared/{token}/done"),
    ("PUT", "/api/shared/{token}/writer-brief"),
    ("POST", "/api/shared/{token}/uploads"),
    ("GET", "/api/shared/{token}/uploads/{upload_id}"),
    ("GET", "/api/view/{token}"),  # a link to a site's figures is its own proof too (0232)
    ("POST", "/api/view/{token}/unlock"),
    ("GET", "/api/view/{token}/site-icons"),
    ("GET", "/api/view/{token}/screens/{screen}"),
    ("GET", "/api/view/{token}/report"),
    ("POST", "/api/stop-emails"),  # what the email holds is its own proof (0234)
    # Checks who is asking itself: an error page would leave a new password in the address (0068)
    ("GET", "/api/publishing/callback"),
    ("GET", "/api/access/invite/{token}"),  # opened before the person has an account
    ("POST", "/api/access/invite/{token}"),
    ("GET", "/api/access/reset/{token}"),
    ("POST", "/api/access/reset/{token}"),
}
NOBODY = "00000000-0000-4000-8000-000000000000"


# The public API publishes its schema without a token. It holds no data.
SCHEMAS = {"/api/v1/openapi.json"}


def _operations(callback) -> PathView | None:
    """The API operations behind a URL, if Django Ninja made it."""
    for cell in getattr(callback, "__closure__", None) or ():
        if isinstance(cell.cell_contents, PathView):
            return cell.cell_contents
    return None


def _walk(patterns, prefix: str = ""):
    """Each view in the URL config, at the address Django itself would give it."""
    for pattern in patterns:
        regex = prefix + pattern.pattern.regex.pattern.removeprefix("^")
        if isinstance(pattern, URLResolver):
            yield from _walk(pattern.url_patterns, regex)
            continue
        # Django's own reading of the pattern: the shortest address it matches.
        ((address, params),) = normalize(regex)[:1]
        address = "/" + address % {name: f"{{{name}}}" for name in params}
        # Ask the resolver too, so an address read wrongly cannot be checked in place of the real one.
        # Django Ninja names one address once per operation; any of those names reaches the same view.
        found = resolve(re.sub(r"\{\w+\}", NOBODY, address))
        same = found.func is pattern.callback or (
            _operations(found.func) is not None and _operations(found.func) is _operations(pattern.callback)
        )
        # An API's home only answers "not found", and another API mounted first may cover it.
        home = getattr(pattern.callback, "func", None) is default_home
        assert same or home, f"{address} does not reach its own view"
        yield address, pattern.callback


def routes() -> list[tuple[str, str]]:
    """Every API route in the URL config, so an API mounted later is checked too."""
    found = []
    for address, callback in _walk(get_resolver().url_patterns):
        view = _operations(callback)
        # Each API's home only answers "not found"; the framework adds it to place the API.
        home = getattr(callback, "func", None) is default_home
        # An API operation is checked wherever it is mounted, even where its address
        # could leave out "api/". Anything else under /api/ must be one.
        if view is None and (not address.startswith("/api/") or home or address in SCHEMAS):
            continue
        assert view is not None, f"{address} is not an API operation; check its access and list it here"
        for operation in view.operations:
            found.extend((method, address) for method in operation.methods)
    return sorted(set(found))


BEARER = [route for route in routes() if route[1].startswith("/api/v1/")]
# A site's own secret opens these, and nothing else does (decision 0185). tests/test_crawler_logs.py has
# what one site's secret can't do to another.
SITE_SECRET = {("POST", "/api/crawler-logs/{log_id}")}
PRIVATE = [route for route in routes() if route not in OPEN | SITE_SECRET and route not in BEARER]
# What each route needs in its body to get past validation and reach the lookup.
REPORT = {
    "title": "A report",
    "about": {"measures": ["clicks"]},
    "sections": [{"kind": "totals"}],
}
FILTERS = '[{"on":"address","operator":"contains","value":"a"}]'
BODIES = {
    ("POST", "/api/sites/{site_id}/crawler-log/cloudflare"): {"token": "made-up-token-0123456789"},
    ("POST", "/api/sites/{site_id}/crawler-log/cloudflare/remove"): {"token": "made-up-token-0123456789"},
    ("PUT", "/api/sites/{site_id}/not-found/titles"): {"titles": ["page not found"]},
    ("POST", "/api/v1/briefs/{brief_id}/links"): {"address": "https://example.com/", "revision": 0},
    ("PUT", "/api/v1/briefs/{brief_id}/links/skipped"): {"address": "https://example.com/", "skipped": True},
    ("PUT", "/api/briefs/{brief_id}/draft/links-skipped"): {
        "address": "https://example.com/",
        "skipped": True,
    },
    ("POST", "/api/sites/{site_id}/links"): {"shows": {"screens": ["chart"], "measures": ["clicks"]}},
    ("PUT", "/api/brand"): {"name": "mine now"},
    ("PUT", "/api/site-reports/{site_report_id}"): REPORT,
    ("POST", "/api/sites/{site_id}/site-reports"): REPORT,
    ("PUT", "/api/site-links/{site_link_id}"): {"shows": {"screens": ["chart"], "measures": ["clicks"]}},
    ("PATCH", "/api/briefs/{brief_id}"): {"title": "mine now"},
    ("PUT", "/api/briefs/{brief_id}/terms"): {"off": [], "added": []},
    ("PATCH", "/api/briefs/{brief_id}/targets"): {"words": 900},
    ("PATCH", "/api/v1/briefs/{brief_id}/targets"): {"words": 900},
    ("POST", "/api/briefs/{brief_id}/pages"): {"urls": []},
    ("POST", "/api/briefs/{brief_id}/also"): {"also": ["a keyword"]},
    ("PUT", "/api/briefs/{brief_id}/draft"): {"doc": DOC, "revision": 0},
    ("POST", "/api/briefs/{brief_id}/draft/unsaved"): {"doc": DOC, "revision": 0},
    ("POST", "/api/briefs/{brief_id}/versions"): {"name": "mine", "revision": 0},
    ("PUT", "/api/briefs/{brief_id}/versions/{version_id}/name"): {"name": "mine"},
    ("POST", "/api/briefs/{brief_id}/versions/{version_id}/restore"): {"parts": ["text"], "revision": 0},
    ("PUT", "/api/briefs/{brief_id}/draft/facts"): {"fact": "a fact", "ticked": True},
    ("PUT", "/api/shared/{token}/draft/facts"): {"fact": "a fact", "ticked": True},
    ("PUT", "/api/briefs/{brief_id}/draft/facts/choice"): {"facts": ["a fact"], "choice": "covered"},
    ("PUT", "/api/shared/{token}/draft/facts/choice"): {"facts": ["a fact"], "choice": "covered"},
    ("PUT", "/api/briefs/{brief_id}/draft/facts/ignored"): {"facts": ["a fact"], "ignored": True},
    ("PUT", "/api/shared/{token}/draft/facts/ignored"): {"facts": ["a fact"], "ignored": True},
    ("POST", "/api/briefs/{brief_id}/draft/check"): {"revision": 0},
    ("PUT", "/api/briefs/{brief_id}/done"): {"done": True},
    ("POST", "/api/sites/{site_id}/notes"): {"text": "mine", "start": "2026-11-10"},
    ("PUT", "/api/sites/{site_id}/notes/{note_id}"): {"text": "mine", "start": "2026-11-10"},
    ("PUT", "/api/sites/{site_id}/rereading"): {"on": False},
    ("POST", "/api/sites/{site_id}/moves"): {
        "moves": [{"old": "https://example.com/a", "new": "https://example.com/b"}]
    },
    ("POST", "/api/sites/{site_id}/seo-tests"): {
        "name": "x",
        "weeks": 4,
        "changed": "2026-11-10",
        "pages": ["00000000-0000-4000-8000-000000000000"],
    },
    ("PUT", "/api/shared/{token}/draft/links-skipped"): {"address": "https://example.com/", "skipped": True},
    ("PUT", "/api/shared/{token}/done"): {"done": True},
    ("PUT", "/api/v1/briefs/{brief_id}/done"): {"done": True},
    ("PUT", "/api/v1/briefs/{brief_id}/draft"): {"doc": DOC, "revision": 0},
    ("PUT", "/api/v1/briefs/{brief_id}/publications/{connection_id}"): {"status": "pending"},
    ("POST", "/api/v1/briefs/{brief_id}/publications/{connection_id}/send"): {},
    ("POST", "/api/briefs/{brief_id}/draft/import"): {"url": "https://outside.example/"},
    ("PUT", "/api/briefs/{brief_id}/writer-brief"): {"doc": DOC, "revision": 0},
    ("POST", "/api/briefs/{brief_id}/links"): {},
    ("PATCH", "/api/people/{user_id}"): {"role": "member"},
    ("PATCH", "/api/folders/{folder_id}"): {"name": "mine now"},
    ("PATCH", "/api/tags/{tag_id}"): {"name": "mine now"},
    ("POST", "/api/sites/{site_id}/saved-reports"): {"report": "close-to-the-top", "name": "mine now"},
    ("PUT", "/api/sites/{site_id}/saved-reports/{saved_id}"): {"name": "mine now"},
    ("PUT", "/api/sites/{site_id}/followed"): {"searches": ["mine now"]},
    ("POST", "/api/publishing/start"): {"address": "example.com"},
    ("POST", "/api/publishing/finish"): {"state": "x", "login": "x", "password": "x"},
    ("PATCH", "/api/publishing/connections/{connection_id}"): {"name": "test"},
    ("POST", "/api/publishing/briefs/{brief_id}/send"): {"connection": NOBODY},
    ("PUT", "/api/publishing/briefs/{brief_id}/settings"): {"connection": NOBODY, "status": "pending"},
    ("PUT", "/api/publishing/briefs/{brief_id}/connections/{connection_id}/link"): {"type": "post", "id": 1},
    ("POST", "/api/publishing/connections/{connection_id}/terms"): {"kind": "tags", "name": "test"},
    ("POST", "/api/automation/tokens"): {"name": "test"},
    ("POST", "/api/automation/webhooks"): {"url": "https://receiver.example/"},
    ("POST", "/api/v1/briefs"): {"keyword": "test"},
    ("POST", "/api/v1/briefs/{brief_id}/pages"): {"urls": []},
    ("POST", "/api/v1/briefs/{brief_id}/also"): {"also": ["a keyword"]},
    ("POST", "/api/v1/briefs/{brief_id}/score"): {"doc": DOC},
    ("POST", "/api/v1/sites/{site_id}/search-console/query"): {},
    ("POST", "/api/v1/sites/{site_id}/reports/{key}"): {},
    ("POST", "/api/invites/{invite_id}/email"): {"token": "x" * 43},
    ("POST", "/api/people/{user_id}/reset-link/email"): {"token": "x" * 43},
    ("POST", "/api/google/connect"): {"product": "search_console", "level": "workspace"},
    ("POST", "/api/google/disconnect"): {"account": str(uuid.uuid4()), "revision": "x"},
    ("PUT", "/api/sites/{site_id}/pages/{page_id}/keyword"): {"keyword": "a keyword"},
    ("POST", "/api/sites/{site_id}/scores/cost"): {},
    ("POST", "/api/sites/{site_id}/opportunities/dismiss"): {"pages": ["0" * 32]},
    ("PUT", "/api/sites/{site_id}/brand-words"): {"words": ["a brand"]},
    ("POST", "/api/sites/{site_id}/brand-words/preview"): {"words": ["a brand"]},
    ("POST", "/api/sites/{site_id}/groups"): {"kind": "page", "name": "A group", "rules": FILTERS},
    ("POST", "/api/sites/{site_id}/groups/preview"): {"kind": "page", "rules": FILTERS},
    ("PATCH", "/api/sites/{site_id}/groups/{group_id}"): {"name": "changed"},
    ("POST", "/api/sites/{site_id}/saved-filters"): {"name": "A filter", "filters": FILTERS},
    ("PATCH", "/api/sites/{site_id}/saved-filters/{filter_id}"): {"filters": FILTERS},
    ("POST", "/api/sites/{site_id}/kept-filters"): {"filters": FILTERS},
    ("POST", "/api/sites/{site_id}/ideas/dismiss"): {"ideas": ["an idea"]},
    ("POST", "/api/sites/{site_id}/ideas/cost"): {"ideas": ["an idea"]},
    ("POST", "/api/sites/{site_id}/ideas/briefs"): {"ideas": ["an idea"], "agreed": 1},
    ("POST", "/api/sites/{site_id}/optimise/cost"): {"pages": ["0" * 32]},
    ("POST", "/api/sites/{site_id}/optimise"): {"pages": ["0" * 32], "agreed": 1},
    ("POST", "/api/sites/{site_id}/scores"): {"agreed": 1},
    ("POST", "/api/sites/{site_id}/analytics/automatic"): {"property_id": "0" * 32, "on": True},
    ("POST", "/api/analytics/kept/{kept_id}/delete"): {
        "name": "a",
        "days": 1,
        "first": "2026-01-01",
        "last": "2026-01-01",
        "parts": 1,
    },
    ("PUT", "/api/sites/{site_id}/analytics"): {"properties": [], "seen": []},
    ("PUT", "/api/overview-layout"): {"boxes": [{"name": "queries", "shown": True}]},
    ("POST", "/api/site-groups"): {"name": "A group", "shared": False, "sites": []},
    ("PUT", "/api/site-groups/{group_id}"): {"name": "Mine now", "shared": True, "sites": []},
    ("POST", "/api/site-moves"): {"old": NOBODY, "new": NOBODY, "moved_on": "2026-01-01"},
    ("PUT", "/api/site-moves/{move_id}"): {"moved_on": "2026-01-01"},
    ("PUT", "/api/all-sites/{site_id}/choice"): {"pinned": True, "hidden": False},
    ("PUT", "/api/sites/{site_id}/search-console"): {"properties": [], "seen": []},
    ("POST", "/api/sites/{site_id}/search-console/import"): {"months": 1},
    ("POST", "/api/sites/{site_id}/search-console/automatic"): {"property_id": "0" * 32, "on": True},
    ("PUT", "/api/sites/{site_id}/google-index/automatic"): {"on": True},
    ("PUT", "/api/sites/{site_id}/web-vitals/automatic"): {"on": True},
    ("POST", "/api/sites/{site_id}/google-index/check"): {"pages": ["0" * 32]},
    ("POST", "/api/search-console/kept/{property_id}/delete"): {
        "name": "https://example.com/",
        "days": 1,
        "first": "2026-01-01",
        "last": "2026-01-01",
        "parts": 1,
    },
    ("POST", "/api/bing/keys"): {"name": "", "key": "a-made-up-bing-key"},
    ("PUT", "/api/sites/{site_id}/bing"): {"url": ""},
    ("POST", "/api/sites/{site_id}/bing/automatic"): {"on": True},
    ("POST", "/api/bing/kept/{bing_site_id}/delete"): {"name": "https://a.example/"},
    ("POST", "/api/search-console/about"): {"site_url": "sc-domain:a.example"},
    ("POST", "/api/new-sites"): {"sites": [{"name": "A site", "home": "a.example", "country": "AU"}]},
    ("POST", "/api/alerts/mark"): {"alerts": ["0" * 32], "status": "resolved"},
    ("PUT", "/api/sites/{site_id}/alerts/checks/{name}"): {"on": False},
    ("POST", "/api/sites/{site_id}/alerts/own/try"): {},
    ("POST", "/api/sites/{site_id}/alerts/own"): {"rule": {}},
    ("PUT", "/api/sites/{site_id}/alerts/own/{own_id}"): {"name": "Mine now", "rule": {}},
    ("POST", "/api/sites/{site_id}/alerts/places"): {"kind": "slack", "levels": ["look"]},
    ("PUT", "/api/sites/{site_id}/alerts/places/{place_id}"): {"kind": "slack", "levels": ["look"]},
    ("POST", "/api/sites"): {
        "name": "A site",
        "home": "https://example.com/",
        "markets": [{"country": "AU"}],
    },
    ("PUT", "/api/sites/{site_id}"): {
        "name": "Mine now",
        "home": "https://example.com/",
        "markets": [{"country": "AU"}],
        "is_default": True,
    },
}


# Parts of an address that aren't IDs, where one that isn't on the list is refused before anything else.
CHOICES = {"what": "script"}
# What a route needs after its address, for the same reason as BODIES.
QUERIES = {
    ("GET", "/api/sites/{site_id}/visits/beside"): "?start=2026-11-10&end=2026-11-10",
    ("GET", "/api/v1/sites/{site_id}/page-links"): "?address=https://theirs.example/",
    ("GET", "/api/v1/sites/{site_id}/page-linkers"): "?address=https://theirs.example/",
    ("GET", "/api/v1/sites/{site_id}/indexing/page"): "?address=https://theirs.example/",
    ("GET", "/api/v1/sites/{site_id}/web-vitals/page"): "?address=https://theirs.example/",
}


def fill(path: str, **ids: str) -> str:
    ids = {**CHOICES, **ids}
    return re.sub(r"\{(\w+)\}", lambda m: str(ids.get(m.group(1), NOBODY)), path)


def test_the_list_of_open_routes_is_current():
    assert set(routes()) >= OPEN
    assert len(PRIVATE) >= 20
    assert {address for address, _ in _walk(get_resolver().url_patterns)} >= SCHEMAS


def test_the_route_walk_finds_an_api_mounted_later(monkeypatch):
    extra = NinjaAPI(urls_namespace="extra-test", docs_url=None, openapi_url=None)
    extra.get("/report")(lambda request: {})
    urlconf = types.ModuleType("extra_test_urls")
    matched = NinjaAPI(urls_namespace="matched-test", docs_url=None, openapi_url=None)
    matched.get("/items/{item_id}")(lambda request, item_id: {})
    optional = NinjaAPI(urls_namespace="optional-test", docs_url=None, openapi_url=None)
    optional.get("/report")(lambda request: {})
    prefixless = NinjaAPI(urls_namespace="prefixless-test", docs_url=None, openapi_url=None)
    prefixless.get("/report")(lambda request: {})
    urlconf.urlpatterns = [
        url_path("api/extra/", extra.urls),
        re_path(r"^api/matched/", matched.urls),
        re_path(r"^api(?:/v2)?/optional/", optional.urls),
        re_path(r"^(?:api/)?prefixless/", prefixless.urls),
        *get_resolver().url_patterns,
    ]
    monkeypatch.setitem(sys.modules, urlconf.__name__, urlconf)
    with override_settings(ROOT_URLCONF=urlconf.__name__):
        assert ("GET", "/api/extra/report") in routes()
        assert ("GET", "/api/matched/items/{item_id}") in routes()
        assert ("GET", "/api/optional/report") in routes()
        # Reached at /api/prefixless/report too: an API operation is checked wherever it is.
        assert ("GET", "/prefixless/report") in routes()
        urlconf.urlpatterns.insert(0, url_path("api/plain/", lambda request: None))
        clear_url_caches()
        with pytest.raises(AssertionError, match="/api/plain/ is not an API operation"):
            routes()
    clear_url_caches()


@pytest.mark.parametrize(("method", "path"), PRIVATE)
def test_every_other_route_needs_a_session(client, method, path):
    assert send(client, method.lower(), fill(path), BODIES.get((method, path))).status_code == 401


@pytest.mark.parametrize(("method", "path"), BEARER)
def test_every_public_route_needs_a_bearer_token_even_with_a_session(owner, method, path):
    address = fill(path) + QUERIES.get((method, path), "")
    body = BODIES.get((method, path))
    assert send(owner, method.lower(), address, body).status_code == 401
    _, secret = ApiToken.issue(Workspace.objects.get(), "test", User.objects.get(email="sam@example.com"))
    response = Client(enforce_csrf_checks=True).generic(
        method,
        address,
        data=json.dumps(body) if body is not None else "",
        content_type="application/json",
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert response.status_code in (200, 201, 404)


@pytest.mark.parametrize(("method", "path"), sorted(SITE_SECRET))
def test_a_session_or_an_access_token_doesnt_stand_in_for_a_sites_secret(owner, method, path):
    assert send(owner, method.lower(), fill(path)).status_code == 401
    _, secret = ApiToken.issue(Workspace.objects.get(), "test", User.objects.get(email="sam@example.com"))
    response = Client().generic(method, fill(path), headers={"Authorization": f"Bearer {secret}"})
    assert response.status_code == 401


@pytest.mark.parametrize(("method", "path"), [r for r in PRIVATE if r[0] != "GET"])
def test_every_route_that_changes_something_needs_the_csrf_token(owner, method, path):
    blocked = getattr(owner, method.lower())(fill(path), data="{}", content_type="application/json")
    assert blocked.status_code == 403


@pytest.mark.parametrize(("method", "path"), [r for r in PRIVATE + BEARER if "{" in r[1]])
def test_no_route_reaches_into_another_workspace(owner, method, path):
    organisation = Organisation.objects.create(name="Other")
    other = Workspace.objects.create(organisation=organisation, name="Other")
    stranger = User.objects.create_user("kim@other.example", "a long enough passphrase", name="Kim")
    member_of(user=stranger, organisation=organisation, role=Membership.Role.MEMBER)
    theirs = Brief.objects.create(workspace=other, keyword="theirs", country="AU")
    Draft.objects.create(workspace=other, brief=theirs)
    link = ShareLink.objects.create(workspace=other, brief=theirs)
    invite = Invite.objects.create(
        workspace=other,
        email="lee@other.example",
        role=Membership.Role.MEMBER,
        token_hash=new_link_token()[1],
        expires="2999-01-01T00:00:00Z",
    )
    token, _ = ApiToken.issue(other, "theirs", stranger)
    hook = Webhook.objects.create(
        workspace=other, url="https://receiver.example/", secret="test", created_by=stranger
    )
    folder = Folder.objects.create(workspace=other, name="Theirs")
    tag = Tag.objects.create(workspace=other, name="Theirs")
    site = Site.objects.create(
        workspace=other, name="Theirs", home="https://theirs.example/", is_default=True
    )
    shared = SiteLink.objects.create(workspace=other, site=site, shows={})
    written = SiteReport.objects.create(workspace=other, site=site, title="Theirs", about={}, sections=[])
    # The one in `QUERIES`, so that only the site keeps it from being found.
    now = timezone.now()
    page = Page.objects.create(workspace=other, address=site.home, first_seen=now, last_seen=now)
    SitePage.objects.create(workspace=other, site=site, page=page, listed=now)
    key, host, rest = page_key(site.home)
    PageUrl.objects.create(workspace=other, page=page, key=key, host=host, path=rest)
    connected = PublishConnection.objects.create(
        workspace=other,
        site=site,
        name="Theirs",
        rest_root="https://theirs.example/wp-json/",
        password="abcdEFGH1234ijklMNOP5678",
        connected_by=stranger,
    )
    alert = Alert.objects.create(
        workspace=other,
        site=site,
        check_name="search.clicks-fell",
        severity="look",
        title="Theirs",
        updated=timezone.now(),
        changed=timezone.now(),
    )
    own = OwnAlert.objects.create(workspace=other, site=site, name="Theirs", rule={"metric": "clicks"})
    place = Destination.objects.create(workspace=other, site=site, kind="webhook", webhook=hook, by=stranger)
    group = SiteGroup.objects.create(workspace=other, site=site, kind="page", name="Theirs")
    # Routes name both kinds of group `group_id`, so one id is a group of each.
    GroupOfSites.objects.create(id=group.id, workspace=other, name="Theirs", owner=stranger, shared=True)
    move = SiteMove.objects.create(workspace=other, old=site, new=site, moved_on="2026-01-02")
    kept = Property.objects.create(workspace=other, site_url="https://theirs.example/", level="workspace")
    saved = SavedReport.objects.create(workspace=other, site=site, report="close-to-the-top", name="Theirs")
    version = DraftVersion.objects.create(
        workspace=other,
        brief=theirs,
        created=timezone.now(),
        revision=0,
        last_revision=0,
        fingerprint="",
        size=1,
        doc=DOC,
        featured_mode="first",
        social_mode="featured",
    )
    address = fill(
        path,
        version_id=version.id,
        property_id=kept.id,
        connection_id=connected.id,
        brief_id=theirs.id,
        link_id=link.id,
        site_link_id=shared.id,
        site_report_id=written.id,
        user_id=stranger.id,
        invite_id=invite.id,
        token_id=token.id,
        hook_id=hook.id,
        folder_id=folder.id,
        tag_id=tag.id,
        site_id=site.id,
        alert_id=alert.id,
        own_id=own.id,
        place_id=place.id,
        name="search.clicks-fell",
        saved_id=saved.id,
        by="words",
        group_id=group.id,
        move_id=move.id,
    ) + QUERIES.get((method, path), "")
    body = BODIES.get((method, path))
    if (method, path) in BEARER:
        _, secret = ApiToken.issue(
            Workspace.objects.get(name="My workspace"), "ours", User.objects.get(email="sam@example.com")
        )
        response = Client().generic(
            method,
            address,
            data=json.dumps(body) if body is not None else "",
            content_type="application/json",
            headers={"Authorization": f"Bearer {secret}"},
        )
    else:
        response = send(owner, method.lower(), address, body)
    assert response.status_code == 404
    theirs.refresh_from_db()
    assert (theirs.keyword, theirs.title) == ("theirs", "")
    connected.refresh_from_db()
    assert (connected.name, connected.removed) == ("Theirs", None)
    assert Membership.objects.get(user=stranger).role == Membership.Role.MEMBER
    assert not ShareLink.objects.get(id=link.id).revoked and not Invite.objects.get(id=invite.id).revoked
    assert not Upload.objects.exists() and ShareLink.objects.count() == 1
    assert Site.objects.get(id=site.id).name == "Theirs"
    assert SiteLink.objects.get().revoked is None and SiteReport.objects.get().title == "Theirs"
    assert SavedReport.objects.get().name == "Theirs" and not FollowedSearch.objects.exists()
    assert Alert.objects.get().status == "open" and not SiteCheck.objects.exists()
    assert OwnAlert.objects.get().name == "Theirs"
    assert Destination.objects.get().kind == "webhook"
    token.refresh_from_db()
    hook.refresh_from_db()
    assert token.revoked is None and hook.revoked is None and not hook.deliveries.exists()


def test_a_share_link_reaches_one_brief_and_nothing_else(owner):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    other = send(owner, "post", "/api/briefs", {"keyword": "rye bread"}).json()
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": True}).json()
    assert len(link["token"]) >= 32

    writer = Client(enforce_csrf_checks=True)
    seen = writer.get(f"/api/shared/{link['token']}").json()
    assert set(seen) == {
        "keyword", "country", "status", "target", "can_edit", "can_edit_brief", "label", "weights", "data",
        "draft", "writer_brief", "max_upload_bytes", "images", "ai_weights", "ai_pages", "progress",
    }  # fmt: skip
    for method, path in PRIVATE:
        address = fill(path, brief_id=other["id"])
        assert send(writer, method.lower(), address, BODIES.get((method, path))).status_code == 401
    # The token is not a brief id, and a brief id is not a token.
    assert writer.get(f"/api/shared/{made['id']}").status_code == 404
    assert writer.get(f"/api/briefs/{link['token']}").status_code in (401, 422)


def test_pages_say_what_the_browser_may_load(owner):
    for address in ("/api/session", "/api/briefs", "/api/nothing-here"):
        response = owner.get(address)
        assert response.headers["Content-Security-Policy"] == POLICY
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
    assert "script-src 'self'" in POLICY and "unsafe-eval" not in POLICY
    assert "'unsafe-inline'" not in POLICY.split("script-src")[1].split(";")[0]


def test_link_tokens_are_kept_out_of_the_logs():
    token = "qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN"
    for address in (
        "/api/shared/",
        "/s/",
        "/api/view/",
        "/view/",
        "/api/access/invite/",
        "/api/access/reset/",
        "/invite/",
        "/reset/",
    ):
        line = redact(f"GET {address}{token}/draft HTTP/1.1")
        assert token not in line and f"{address}[redacted]/draft" in line
    assert redact("GET /api/briefs/f7ddcaf2-efa3-4230-b9d2-da823302570f HTTP/1.1").endswith(
        "f7ddcaf2-efa3-4230-b9d2-da823302570f HTTP/1.1"
    )
    assert redact("https://oo.example/s/" + token) == "https://oo.example/s/[redacted]"
    # An image's key, and a writer's link and key, are a working copy of the image.
    image = "f7ddcaf2-efa3-4230-b9d2-da823302570f"
    link = "0b0c7f4e-2b8e-4d5c-9b1a-6d7e8f901234"
    key = "Zx9_-aB3cD4eF5gH6iJ7kL8mN9oP0qR1"
    assert redact(f'"GET /api/uploads/{image}/{key} HTTP/1.1" 200') == (
        f'"GET /api/uploads/{image}/[redacted] HTTP/1.1" 200'
    )
    line = redact(f"GET https://oo.example/api/uploads/{image}/{link}/{key}?x=1 HTTP/1.1")
    assert key not in line and link not in line and f"/api/uploads/{image}/[redacted]?x=1" in line
    # The address the draft keeps holds no secret and is left alone.
    assert redact(f"GET /api/uploads/{image} HTTP/1.1") == f"GET /api/uploads/{image} HTTP/1.1"

    # The web server's access log, and the app's own line for a refused request.
    spec = importlib.util.spec_from_file_location(
        "gunicorn_conf", Path(__file__).resolve().parents[1] / "gunicorn.conf.py"
    )
    conf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(conf)
    assert issubclass(conf.logger_class, conf.Logger)
    refused = logging.LogRecord(
        "django.request", logging.WARNING, "", 0, "Forbidden: %s", (f"/api/shared/{token}/draft",), None
    )
    assert RedactTokens().filter(refused)
    assert refused.getMessage() == "Forbidden: /api/shared/[redacted]/draft"
    assert "redact_tokens" in settings.LOGGING["handlers"]["console"]["filters"]


def _handlers(logger: logging.Logger) -> list[logging.Handler]:
    found: list[logging.Handler] = []
    while logger:
        found += logger.handlers
        logger = logger.parent if logger.propagate else None
    return found


@pytest.mark.parametrize(
    ("name", "level", "message", "args"),
    [
        # The development server's line for each request.
        ("django.server", logging.INFO, '"%s" %s %s', ("GET /api/shared/{} HTTP/1.1", "200", "512")),
        # Django's line for a refused request.
        ("django.request", logging.WARNING, "Forbidden: %s", ("/api/shared/{}/draft",)),
        ("django.security.csrf", logging.WARNING, "Forbidden (%s): %s", ("CSRF", "/s/{}")),
    ],
)
def test_lines_django_writes_itself_are_redacted_too(name, level, message, args, settings):
    # Django's own console handler writes only in development, which is where it leaked.
    settings.DEBUG = True
    token = "qUlndL4nTaJ5P55hlCgXL5Ocea8BNntN"
    logger = logging.getLogger(name)
    streams = [handler for handler in _handlers(logger) if isinstance(handler, logging.StreamHandler)]
    assert streams
    written = io.StringIO()
    before = [handler.setStream(written) for handler in streams]
    # Whatever OPENOPTIMIZE_LOG_LEVEL says, the line must be written for the test to mean anything.
    old_level = logger.level
    logger.setLevel(logging.DEBUG)
    try:
        logger.log(level, message, *(arg.format(token) for arg in args))
    finally:
        logger.setLevel(old_level)
        for handler, stream in zip(streams, before, strict=True):
            handler.setStream(stream)

    assert "[redacted]" in written.getvalue()
    assert token not in written.getvalue()


def test_queries_are_never_logged_even_at_debug_level(owner):
    # A query's values include session keys and link tokens, so no log level may write them.
    assert settings.LOGGING["loggers"]["django.db.backends"]["level"] == "WARNING"
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    token = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": True}).json()["token"]
    session = owner.cookies[settings.SESSION_COOKIE_NAME].value

    django_logger = logging.getLogger("django")
    queries = logging.getLogger("django.db.backends")
    streams = [handler for handler in _handlers(queries) if isinstance(handler, logging.StreamHandler)]
    written = io.StringIO()
    before = [handler.setStream(written) for handler in streams]
    old_level, old_cursor = django_logger.level, connection.force_debug_cursor
    django_logger.setLevel(logging.DEBUG)  # as OPENOPTIMIZE_LOG_LEVEL=DEBUG would
    connection.force_debug_cursor = True  # as DJANGO_DEBUG=1 would
    try:
        assert send(owner, "get", "/api/links").status_code == 200
        assert Client().get(f"/api/shared/{token}").status_code == 200
    finally:
        connection.force_debug_cursor = old_cursor
        django_logger.setLevel(old_level)
        for handler, stream in zip(streams, before, strict=True):
            handler.setStream(stream)

    assert session not in written.getvalue()
    assert token not in written.getvalue()
    assert "SELECT" not in written.getvalue()


def test_the_query_log_test_leaves_query_capture_as_it_found_it(owner):
    # Run inside a block that records queries, which turns the debug cursor on.
    with CaptureQueriesContext(connection) as captured:
        test_queries_are_never_logged_even_at_debug_level(owner)
        assert connection.force_debug_cursor
        before = len(captured)
        User.objects.count()
        assert len(captured) == before + 1


def test_a_page_is_fetched_from_the_address_that_was_checked(monkeypatch):
    """A name that answers differently the second time it is looked up gets no second look."""
    answers = iter([["93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946"], ["127.0.0.1"]])
    lookups = []

    def getaddrinfo(host, port, **kwargs):
        lookups.append(host)
        return [(None, None, None, "", (address, port)) for address in next(answers)]

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), request.headers["host"], request.extensions.get("sni_hostname")))
        return httpx.Response(
            200, headers={"content-type": "text/html"}, stream=httpx.ByteStream(b"<p>hello</p>")
        )

    real = httpx.AsyncClient
    monkeypatch.setattr(fetch.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(
        fetch.httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs)
    )
    html, _ = asyncio.run(fetch._direct("https://user:secret@rebind.example:8443/page?x=1"))
    assert html == "<p>hello</p>"
    assert lookups == ["rebind.example"]
    assert seen == [("https://93.184.216.34:8443/page?x=1", "rebind.example:8443", "rebind.example")]


def test_a_redirect_to_a_private_address_is_refused(monkeypatch):
    def getaddrinfo(host, port, **kwargs):
        return [(None, None, None, "", ("10.0.0.5" if host == "inside.example" else "93.184.216.34", port))]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://inside.example/admin"})

    real = httpx.AsyncClient
    monkeypatch.setattr(fetch.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(
        fetch.httpx, "AsyncClient", lambda **kwargs: real(transport=httpx.MockTransport(handler), **kwargs)
    )
    with pytest.raises(fetch.Blocked):
        asyncio.run(fetch._direct("http://outside.example/"))


PRIVATE_ADDRESSES = [
    "0.0.0.0",
    "10.1.2.3",
    "172.16.0.1",
    "192.168.1.1",
    "100.64.0.1",
    "169.254.169.254",
    "::ffff:127.0.0.1",
    "fd00::1",
    "fe80::1",
]


@pytest.mark.parametrize("address", PRIVATE_ADDRESSES)
def test_names_that_resolve_to_private_addresses_are_refused(monkeypatch, address):
    monkeypatch.setattr(
        fetch.socket, "getaddrinfo", lambda host, port, **kwargs: [(None, None, None, "", (address, port))]
    )
    with pytest.raises(fetch.Blocked):
        fetch.check_public("http://looks-public.example/")


@pytest.mark.parametrize(
    "origin",
    [
        "https://n-abc123-0lu-script.googleusercontent.com",
        "https://n-abc123-1lu-script.googleusercontent.com",
    ],
)
def test_shared_routes_allow_google_addon_cors_without_credentials(owner, origin, settings):
    settings.ADDON_PRIVATE_NETWORK = True  # off by default (docs/decisions/0031)
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": True}).json()
    token = link["token"]

    writer = Client()
    preflight = writer.options(
        f"/api/shared/{token}/draft",
        HTTP_ORIGIN=origin,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="PUT",
        HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type",
        HTTP_ACCESS_CONTROL_REQUEST_PRIVATE_NETWORK="true",
    )
    assert preflight.status_code == 204
    assert preflight.headers["Access-Control-Allow-Origin"] == origin
    assert preflight.headers["Access-Control-Allow-Methods"] == "GET, PUT, OPTIONS"
    assert preflight.headers["Access-Control-Allow-Headers"] == "Content-Type"
    assert preflight.headers["Access-Control-Allow-Private-Network"] == "true"
    assert "Access-Control-Allow-Credentials" not in preflight.headers
    assert "Origin" in preflight.headers["Vary"]

    got = writer.get(f"/api/shared/{token}", HTTP_ORIGIN=origin)
    assert got.status_code == 200
    assert got.headers["Access-Control-Allow-Origin"] == origin
    assert "Access-Control-Allow-Credentials" not in got.headers
    assert "Origin" in got.headers["Vary"]

    saved = writer.put(
        f"/api/shared/{token}/draft",
        data='{"doc": {"type": "doc", "content": [{"type": "paragraph"}]}, "revision": 0}',
        content_type="application/json",
        HTTP_ORIGIN=origin,
    )
    assert saved.status_code == 200
    assert saved.headers["Access-Control-Allow-Origin"] == origin
    assert "Access-Control-Allow-Credentials" not in saved.headers


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "https://googleusercontent.com.evil.example",
        "http://n-abc123-0lu-script.googleusercontent.com",
    ],
)
def test_shared_routes_refuse_other_origins_on_cors(owner, origin):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": True}).json()
    token = link["token"]

    writer = Client()
    preflight = writer.options(
        f"/api/shared/{token}/draft",
        HTTP_ORIGIN=origin,
        HTTP_ACCESS_CONTROL_REQUEST_METHOD="PUT",
        HTTP_ACCESS_CONTROL_REQUEST_PRIVATE_NETWORK="true",
    )
    assert preflight.status_code == 403
    assert "Access-Control-Allow-Origin" not in preflight.headers
    assert "Access-Control-Allow-Private-Network" not in preflight.headers

    got = writer.get(f"/api/shared/{token}", HTTP_ORIGIN=origin)
    assert got.status_code == 200
    assert "Access-Control-Allow-Origin" not in got.headers

    saved = writer.put(
        f"/api/shared/{token}/draft",
        data='{"doc": {"type": "doc", "content": [{"type": "paragraph"}]}, "revision": 0}',
        content_type="application/json",
        HTTP_ORIGIN=origin,
    )
    assert saved.status_code == 200
    assert "Access-Control-Allow-Origin" not in saved.headers


def test_non_shared_and_upload_routes_never_send_cors_headers(owner):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": True}).json()
    origin = "https://n-abc123-0lu-script.googleusercontent.com"

    for path in ("/api/session", "/api/briefs", f"/api/shared/{link['token']}/uploads"):
        response = owner.options(path, HTTP_ORIGIN=origin, HTTP_ACCESS_CONTROL_REQUEST_METHOD="GET")
        assert "Access-Control-Allow-Origin" not in response.headers
        get_response = owner.get(path, HTTP_ORIGIN=origin)
        assert "Access-Control-Allow-Origin" not in get_response.headers


def test_configured_addon_cors_origins_are_allowed(owner, monkeypatch):
    monkeypatch.setattr(settings, "ADDON_CORS_ORIGINS", ["https://preview.openoptimize.test"])
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": False}).json()

    got = Client().get(f"/api/shared/{link['token']}", HTTP_ORIGIN="https://preview.openoptimize.test")
    assert got.status_code == 200
    assert got.headers["Access-Control-Allow-Origin"] == "https://preview.openoptimize.test"


def test_route_walk_covers_public_and_automation_apis():
    assert {route for route in routes() if route[1].startswith(("/api/v1/", "/api/automation/"))} == {
        ("GET", "/api/v1/me"),
        ("GET", "/api/v1/meta"),
        ("GET", "/api/v1/sites/{site_id}/analytics"),
        ("GET", "/api/v1/sites/{site_id}/analytics/not-found"),
        ("GET", "/api/v1/briefs"),
        ("POST", "/api/v1/briefs"),
        ("GET", "/api/v1/folders"),
        ("GET", "/api/v1/tags"),
        ("GET", "/api/v1/briefs/{brief_id}"),
        ("POST", "/api/v1/briefs/{brief_id}/pages"),
        ("POST", "/api/v1/briefs/{brief_id}/also"),
        ("GET", "/api/v1/briefs/{brief_id}/draft"),
        ("GET", "/api/v1/uploads/{upload_id}"),
        ("PUT", "/api/v1/briefs/{brief_id}/draft"),
        ("POST", "/api/v1/briefs/{brief_id}/score"),
        ("GET", "/api/v1/briefs/{brief_id}/ai-score"),
        ("GET", "/api/v1/briefs/{brief_id}/links"),
        ("POST", "/api/v1/briefs/{brief_id}/links"),
        ("PUT", "/api/v1/briefs/{brief_id}/links/skipped"),
        ("PATCH", "/api/v1/briefs/{brief_id}/targets"),
        ("PUT", "/api/v1/briefs/{brief_id}/done"),
        ("GET", "/api/v1/connections"),
        ("GET", "/api/v1/briefs/{brief_id}/publications"),
        ("PUT", "/api/v1/briefs/{brief_id}/publications/{connection_id}"),
        ("POST", "/api/v1/briefs/{brief_id}/publications/{connection_id}/send"),
        ("GET", "/api/v1/publications/{publication_id}"),
        ("GET", "/api/v1/sites"),
        ("GET", "/api/v1/sites/{site_id}/crawlers"),
        ("GET", "/api/v1/sites/{site_id}/crawlers/ai"),
        ("GET", "/api/v1/sites/{site_id}/crawlers/not-found"),
        ("GET", "/api/v1/sites/{site_id}/crawlers/not-visited"),
        ("GET", "/api/v1/sites/{site_id}/crawlers/page"),
        ("GET", "/api/v1/sites/{site_id}/crawlers/pages"),
        ("GET", "/api/v1/sites/{site_id}/search-console"),
        ("POST", "/api/v1/sites/{site_id}/search-console/query"),
        ("GET", "/api/v1/sites/{site_id}/reports"),
        ("GET", "/api/v1/site-reports/{site_report_id}"),
        ("GET", "/api/v1/sites/{site_id}/links"),
        ("GET", "/api/v1/sites/{site_id}/site-reports"),
        ("POST", "/api/v1/sites/{site_id}/reports/{key}"),
        ("GET", "/api/v1/sites/{site_id}/changes"),
        ("GET", "/api/v1/sites/{site_id}/page-changes"),
        ("GET", "/api/v1/sites/{site_id}/page-changes/{change_id}"),
        ("GET", "/api/v1/sites/{site_id}/search-updates"),
        ("GET", "/api/v1/sites/{site_id}/seo-tests"),
        ("GET", "/api/v1/sites/{site_id}/seo-tests/{test_id}"),
        ("GET", "/api/v1/sites/{site_id}/moves"),
        ("GET", "/api/v1/sites/{site_id}/internal-links"),
        ("GET", "/api/v1/sites/{site_id}/page-links"),
        ("GET", "/api/v1/sites/{site_id}/page-linkers"),
        ("GET", "/api/v1/sites/{site_id}/indexing"),
        ("GET", "/api/v1/sites/{site_id}/indexing/pages"),
        ("GET", "/api/v1/sites/{site_id}/indexing/page"),
        ("GET", "/api/v1/sites/{site_id}/indexing/sitemaps"),
        ("GET", "/api/v1/sites/{site_id}/web-vitals"),
        ("GET", "/api/v1/sites/{site_id}/web-vitals/pages"),
        ("GET", "/api/v1/sites/{site_id}/web-vitals/page"),
        ("GET", "/api/v1/sites/{site_id}/groups"),
        ("GET", "/api/v1/sites/{site_id}/groups/figures"),
        ("GET", "/api/v1/sites/{site_id}/branded"),
        ("GET", "/api/v1/sites/{site_id}/anonymized-queries"),
        ("GET", "/api/v1/sites/{site_id}/bing"),
        ("GET", "/api/v1/alerts"),
        ("GET", "/api/v1/alerts/{alert_id}"),
        ("GET", "/api/v1/site-groups"),
        ("GET", "/api/v1/all-sites"),
        ("GET", "/api/v1/all-sites/attention"),
        ("GET", "/api/v1/all-sites/across"),
        ("GET", "/api/v1/site-moves"),
        ("GET", "/api/v1/site-moves/{move_id}"),
        ("GET", "/api/automation/"),
        ("POST", "/api/automation/tokens"),
        ("DELETE", "/api/automation/tokens/{token_id}"),
        ("POST", "/api/automation/webhooks"),
        ("DELETE", "/api/automation/webhooks/{hook_id}"),
        ("POST", "/api/automation/webhooks/{hook_id}/test"),
        ("GET", "/api/automation/webhooks/{hook_id}/deliveries"),
    }
