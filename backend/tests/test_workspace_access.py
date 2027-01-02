"""Access per workspace, with owner, admin, member, viewer and guest roles (decision 0051).

The setting: one organization with two workspaces, A and B, and a second organization
with its own workspace. One login (a guest) belongs to both organizations.
"""

from __future__ import annotations

import ast
import json
import re
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError

from accounts import access
from accounts import api as people_api
from accounts.models import (
    BriefAssignment,
    Invite,
    Membership,
    Organisation,
    ResetLink,
    User,
    Workspace,
    WorkspaceAccess,
    hold_workspace,
    new_link_token,
)
from alerts.models import Alert, Destination, OwnAlert, SiteCheck
from analytics.models import AnalyticsProperty
from bing.models import BingKey, BingLink, BingSite
from briefs import api as briefs_api
from briefs import groups, jobs, sample
from briefs.models import Brief, Draft, DraftVersion, Folder, Job, ShareLink, Tag, Upload
from changes.models import Move, Note, PageVersion, SeoTest, SeoTestPage
from filters.models import BrandWords, KeptFilter, SavedFilter, SiteGroup
from googledata.models import Property, WorkspaceConnection
from portfolio.models import GroupedSite, OverviewLayout, SiteChoice, SiteMove
from portfolio.models import SiteGroup as GroupOfSites
from publicapi import api as publicapi_api
from publicapi.models import ApiToken, Webhook, WebhookDelivery
from publishing.models import Publication, PublishAttempt, PublishConnection
from reports.models import FollowedSearch, SavedReport
from sharing.models import SiteLink, SiteReport
from sites.models import Page, PageUrl, Site, SitePage
from usage.models import Budget
from workspaces import exports
from workspaces.models import ExportPart, WorkspaceExport
from workspaces.removed import purge_suspended

from .helpers import DOC, OWNER, member_of, send
from .test_publicapi import bearer, sent  # noqa: F401 - a fixture
from .test_security import BODIES, PRIVATE, QUERIES, fill

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "a long enough passphrase"
NEW_PASSWORD = {"password": "a new passphrase!"}
BACKEND = Path(__file__).resolve().parents[1]


def _login(email: str) -> Client:
    client = Client(enforce_csrf_checks=True)
    response = send(client, "post", "/api/login", {"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.content
    return client


def _owner_again(place) -> Client:
    """The owner signed in a second time, in a browser of their own."""
    client = Client(enforce_csrf_checks=True)
    client.force_login(place["people"]["owner"])
    client.get("/api/session")
    return client


def _person(email: str, organisation: Organisation, role: str = "member", **access_rows) -> User:
    """A login in this organization. `access_rows` maps a workspace to a role there."""
    user = User.objects.filter(email=email).first() or User.objects.create_user(email, PASSWORD, name=email)
    membership = Membership.objects.create(user=user, organisation=organisation, role=role)
    for workspace, workspace_role in access_rows.values():
        WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role=workspace_role)
    return user


def _brief(workspace: Workspace, keyword: str, by: User | None = None) -> Brief:
    brief = Brief.objects.create(workspace=workspace, keyword=keyword, country="AU", created_by=by)
    Draft.objects.create(workspace=workspace, brief=brief)
    return brief


def _assign(brief: Brief, user: User) -> None:
    membership = Membership.objects.get(user=user, organisation_id=brief.workspace.organisation_id)
    BriefAssignment.objects.create(workspace=brief.workspace, brief=brief, membership=membership)


@pytest.fixture
def place(client):
    """The organization the first owner set up, a second workspace in it, someone in
    each role, and a second organization that shares a guest with the first."""
    assert send(client, "post", "/api/setup", OWNER).status_code == 200
    a = Workspace.objects.get(name="My workspace")
    org = a.organisation
    b = Workspace.objects.create(organisation=org, name="Workspace B")
    other_org = Organisation.objects.create(name="Other organisation")
    elsewhere = Workspace.objects.create(organisation=other_org, name="Elsewhere")
    people = {
        "owner": User.objects.get(email="sam@example.com"),
        "admin": _person("ada@example.com", org, "admin"),
        "member": _person("mel@example.com", org, a=(a, "member")),
        "viewer": _person("vic@example.com", org, a=(a, "viewer")),
        "guest": _person("gus@example.com", org, a=(a, "guest")),
        "nobody": _person("nora@example.com", org),
        "other_owner": _person("olive@example.com", other_org, "owner"),
    }
    _person("gus@example.com", other_org, e=(elsewhere, "guest"))
    briefs = {
        "mine": _brief(a, "assigned to the guest"),
        "theirs": _brief(a, "not assigned"),
        "in_b": _brief(b, "in workspace b"),
        "elsewhere": _brief(elsewhere, "the other organisation's"),
    }
    _assign(briefs["mine"], people["guest"])
    _assign(briefs["elsewhere"], people["guest"])
    return {"a": a, "b": b, "elsewhere": elsewhere, "people": people, "briefs": briefs, "owner": client}


# --- roles ------------------------------------------------------------------


def test_each_role_is_what_its_rows_say(place):
    a, b = place["a"], place["b"]
    p = place["people"]
    assert [
        access.role_in(p[k].pk, a) for k in ("owner", "admin", "member", "viewer", "guest", "nobody")
    ] == [
        "owner",
        "admin",
        "member",
        "viewer",
        "guest",
        None,
    ]
    # Owners and admins reach every workspace of their organization without a row.
    assert [access.role_in(p[k].pk, b) for k in ("owner", "admin", "member", "viewer", "guest")] == [
        "owner",
        "admin",
        None,
        None,
        None,
    ]
    assert access.role_in(p["owner"].pk, place["elsewhere"]) is None
    assert access.role_in(p["guest"].pk, place["elsewhere"]) == "guest"


def test_the_session_never_lands_in_a_workspace_without_access(place):
    mel = _login("mel@example.com")
    assert mel.get("/api/session").json()["workspace"]["name"] == "My workspace"
    assert send(mel, "post", "/api/session/workspace", {"workspace": str(place["b"].id)}).status_code == 404
    # A session that names B anyway (say, from before access to B ended) works in A instead.
    session = mel.session
    session[access.SESSION_KEY] = str(place["b"].id)
    session.save()
    assert mel.get("/api/session").json()["workspace"]["name"] == "My workspace"
    assert mel.get(f"/api/briefs/{place['briefs']['in_b'].id}").status_code == 404
    assert {b["keyword"] for b in mel.get("/api/briefs").json()["items"]} == {
        "assigned to the guest",
        "not assigned",
    }


def test_an_owner_switches_between_workspaces_of_their_organization(place):
    owner = place["owner"]
    switched = send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    assert switched.json()["workspace"] == {"id": str(place["b"].id), "name": "Workspace B", "role": "owner"}
    assert [b["keyword"] for b in owner.get("/api/briefs").json()["items"]] == ["in workspace b"]
    assert (
        send(owner, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)}).status_code
        == 404
    )


def _ids(place) -> dict:
    """An id for each kind of path parameter, all in workspace A."""
    a, brief = place["a"], place["briefs"]["theirs"]
    link = ShareLink.objects.create(workspace=a, brief=brief, label="Writer")
    invite = Invite.objects.create(
        workspace=a,
        email="new@example.com",
        role="member",
        token_hash=new_link_token()[1],
        expires="2999-01-01T00:00:00Z",
    )
    token, _ = ApiToken.issue(a, "theirs", place["people"]["owner"])
    hook = Webhook.objects.create(
        workspace=a, url="https://receiver.example/", secret="test", created_by=place["people"]["owner"]
    )
    job = Job.objects.create(workspace=a, kind="import_page", payload={"brief_id": str(brief.id)})
    upload = Upload.objects.create(
        workspace=a, brief=brief, name="a.png", kind="image/png", size=3, data=b"png"
    )
    export = WorkspaceExport.objects.create(
        workspace=a, requested_by=place["people"]["owner"], status=WorkspaceExport.Status.READY
    )
    site = Site.objects.create(workspace=a, name="A site", home="https://a.example/", is_default=True)
    shows = {"screens": ["chart"], "measures": ["clicks"]}
    shared = SiteLink.objects.create(workspace=a, site=site, shows=shows)
    written = SiteReport.objects.create(workspace=a, site=site, title="A report", about={}, sections=[])
    site_move = SiteMove.objects.create(workspace=a, old=site, new=site, moved_on="2026-01-02")
    now = timezone.now()
    page = Page.objects.create(workspace=a, address="https://a.example/a", first_seen=now, last_seen=now)
    SitePage.objects.create(workspace=a, site=site, page=page)
    connected = PublishConnection.objects.create(
        workspace=a,
        site=site,
        name="A connection",
        rest_root="https://a.example/wp-json/",
        password="abcdEFGH1234ijklMNOP5678",
        connected_by=place["people"]["owner"],
    )
    publication = Publication.objects.create(workspace=a, brief=brief, connection=connected)
    attempt = PublishAttempt.objects.create(
        workspace=a, publication=publication, connection=connected, action="create", status="draft"
    )
    note = Note.objects.create(
        workspace=a, site=site, about="site", start=now.date(), end=now.date(), text="A note"
    )
    # What the page said, and then something else.
    week_ago = now - timedelta(days=7)
    PageVersion.objects.create(
        workspace=a,
        page=page,
        site=site,
        address=page.address,
        title="Before",
        found=week_ago,
        seen=week_ago,
    )
    change = PageVersion.objects.create(
        workspace=a,
        page=page,
        site=site,
        address=page.address,
        title="After",
        found=now,
        seen=now,
        since=week_ago,
        changed=["title"],
    )
    test = SeoTest.objects.create(workspace=a, site=site, name="A test", changed=now.date(), weeks=4)
    SeoTestPage.objects.create(workspace=a, test=test, key="a.example/a", address=page.address)
    for path, kind in (("/a", PageUrl.Kind.CURRENT), ("/old", PageUrl.Kind.FORMER)):
        PageUrl.objects.create(
            workspace=a, page=page, key=f"a.example{path}", host="a.example", path=path, kind=kind
        )
    move = Move.objects.create(
        workspace=a,
        old="https://a.example/old",
        old_key="a.example/old",
        new=page.address,
        new_key="a.example/a",
        how=Move.How.PERSON,
    )
    version = DraftVersion.objects.create(
        workspace=a,
        brief=brief,
        created=timezone.now(),
        revision=0,
        last_revision=0,
        fingerprint="",
        size=1,
        doc=DOC,
        featured_mode="first",
        social_mode="featured",
    )
    alert = Alert.objects.create(
        workspace=a,
        site=site,
        check_name="search.clicks-fell",
        severity="look",
        title="Clicks fell",
        updated=now,
        changed=now,
    )
    own = OwnAlert.objects.create(workspace=a, site=site, name="Our own", rule={"metric": "clicks"})
    to = Destination.objects.create(
        workspace=a, site=site, kind="webhook", webhook=hook, levels=["look"], by=place["people"]["owner"]
    )
    bing_key = BingKey.objects.create(workspace=a, key_sealed="unreadable", added=now)
    bing_site = BingSite.objects.create(
        workspace=a, key=bing_key, url="https://a.example/", first_asked_at=now
    )
    BingLink.objects.create(workspace=a, site=site, bing_site=bing_site)
    filters = [{"on": "address", "operator": "contains", "value": "b"}]
    group = SiteGroup.objects.create(workspace=a, site=site, kind="page", name="Theirs", rules=filters)
    # Routes name both kinds of group `group_id`, so one id is a group of each.
    GroupOfSites.objects.create(
        id=group.id, workspace=a, name="A group", owner=place["people"]["owner"], shared=True
    )
    saved = SavedFilter.objects.create(
        workspace=a,
        site=site,
        name="Theirs",
        conditions=filters,
        shared=True,
        made_by=place["people"]["owner"],
    )
    return {
        "by": "words",
        "group_id": group.id,
        "filter_id": saved.id,
        "kept_filter_id": KeptFilter.objects.create(
            workspace=a, site=site, digest="0", conditions=filters
        ).id,
        "key_id": bing_key.id,
        "bing_site_id": bing_site.id,
        "alert_id": alert.id,
        "place_id": to.id,
        "own_id": own.id,
        "name": alert.check_name,
        "version_id": version.id,
        "attempt_id": attempt.id,
        "note_id": note.id,
        "change_id": change.id,
        "test_id": test.id,
        "move_id": move.id,
        "connection_id": connected.id,
        "brief_id": brief.id,
        "link_id": link.id,
        "site_link_id": shared.id,
        "site_report_id": written.id,
        "user_id": place["people"]["member"].id,
        "invite_id": invite.id,
        "token_id": token.id,
        "hook_id": hook.id,
        "job_id": job.id,
        "upload_id": upload.id,
        "export_id": export.id,
        "folder_id": Folder.objects.create(workspace=a, name="A folder").id,
        "tag_id": Tag.objects.create(workspace=a, name="A tag").id,
        "site_id": site.id,
        "what": "script",
        "saved_id": SavedReport.objects.create(
            workspace=a, site=site, report="close-to-the-top", name="A report"
        ).id,
        "key": "close-to-the-top",
        "site_move_id": site_move.id,
        "page_id": page.id,
        "kept_id": AnalyticsProperty.objects.create(workspace=a, number="1", name="A property").id,
        "property_id": Property.objects.create(
            workspace=a, site_url="https://a.example/", level="workspace"
        ).id,
        "account_id": WorkspaceConnection.objects.create(
            workspace=a, subject="1001", email="sam@agency.example", token_sealed="unread", connected=now
        ).id,
    }


def _filled(path: str, ids: dict) -> str:
    """Moves of sites and of pages have the same name for their id."""
    return fill(path, **(ids | {"move_id": ids["site_move_id"]} if "/site-moves/" in path else ids))


def _unchanged(place, ids) -> None:
    brief = Brief.objects.get(id=ids["brief_id"])
    assert (brief.title, brief.status) == ("", "queued")
    assert ShareLink.objects.get(id=ids["link_id"]).revoked is None
    assert SiteLink.objects.get().revoked is None and SiteReport.objects.exists()
    assert Invite.objects.get(id=ids["invite_id"]).revoked is None
    assert ApiToken.objects.get(id=ids["token_id"]).revoked is None
    assert Webhook.objects.get(id=ids["hook_id"]).revoked is None
    assert (
        Membership.objects.get(user=place["people"]["member"], organisation=place["a"].organisation).suspended
        is None
    )
    assert WorkspaceAccess.objects.get(membership__user=place["people"]["member"]).role == "member"
    assert Workspace.objects.filter(id=place["a"].id).exists()
    assert Folder.objects.filter(id=ids["folder_id"], name="A folder").exists()
    assert Tag.objects.filter(id=ids["tag_id"], name="A tag").exists()
    assert SiteMove.objects.filter(id=ids["site_move_id"], moved_on="2026-01-02").exists()
    assert GroupOfSites.objects.filter(id=ids["group_id"], name="A group").exists()
    assert Site.objects.filter(id=ids["site_id"], name="A site").exists() and Site.objects.count() == 1
    assert SavedReport.objects.filter(id=ids["saved_id"], name="A report").exists()
    assert SavedReport.objects.count() == 1 and not FollowedSearch.objects.exists()
    assert Alert.objects.get(id=ids["alert_id"]).status == "open" and not SiteCheck.objects.exists()
    assert [(own.id, own.name) for own in OwnAlert.objects.all()] == [(ids["own_id"], "Our own")]
    assert [(to.id, to.levels) for to in Destination.objects.all()] == [(ids["place_id"], ["look"])]
    assert not Webhook.objects.get(id=ids["hook_id"]).deliveries.exists()
    connected = PublishConnection.objects.get()
    assert Publication.objects.get().settings["status"] == "draft"
    assert not Job.objects.filter(kind="publish").exists()
    assert (connected.id, connected.name, connected.removed) == (ids["connection_id"], "A connection", None)
    assert Upload.objects.filter(id=ids["upload_id"]).exists()
    assert not BrandWords.objects.exists()
    assert [(g.id, g.name) for g in SiteGroup.objects.all()] == [(ids["group_id"], "Theirs")]
    saved = SavedFilter.objects.get()
    assert (saved.id, saved.conditions[0]["value"]) == (ids["filter_id"], "b")
    assert BingKey.objects.filter(id=ids["key_id"], problem="").exists()
    assert BingLink.objects.filter(bing_site_id=ids["bing_site_id"]).exists()
    assert not Job.objects.filter(kind="import_bing").exists()
    assert [(note.id, note.text) for note in Note.objects.all()] == [(ids["note_id"], "A note")]
    assert PageVersion.objects.count() == 2
    assert [(move.id, move.apart) for move in Move.objects.all()] == [(ids["move_id"], False)]
    assert [test.id for test in SeoTest.objects.all()] == [ids["test_id"]]
    version = DraftVersion.objects.get()
    assert (version.id, version.labels) == (ids["version_id"], [])
    assert not Budget.objects.exists()
    assert not Draft.objects.filter(done_at__isnull=False).exists()
    assert Brief.objects.filter(workspace=place["a"]).count() == 2
    assert (
        ShareLink.objects.count() == 1
        and not BriefAssignment.objects.filter(brief_id=ids["brief_id"]).exists()
    )


# Routes about the login itself, or about the install rather than a workspace, which
# anyone signed in may use whatever their role.
OWN_LOGIN = {
    ("GET", "/api/meta"),
    ("POST", "/api/logout"),
    ("PATCH", "/api/account"),
    ("POST", "/api/account/password"),
    ("GET", "/api/my-briefs"),
    ("POST", "/api/session/workspace"),
    ("POST", "/api/leave"),
}
# What anyone who sees the workspace may keep for themselves, and nobody else sees.
EACH_THEIR_OWN = {
    ("PUT", "/api/overview-layout"),
    ("PUT", "/api/all-sites/{site_id}/choice"),
    ("POST", "/api/site-groups"),
}
# Valid bodies, so a refusal comes from the access check rather than from the schema.
SPLIT = {"score_split": {"coverage": 60, "usage": 15, "structure": 25}}
OWN_BODIES = {
    **BODIES,
    ("PATCH", "/api/briefs/{brief_id}"): {"title": "changed"},
    ("PUT", "/api/briefs/{brief_id}/done"): {"done": True},
    ("POST", "/api/briefs"): {"keyword": "a new keyword"},
    ("POST", "/api/invites"): {"email": "someone@example.com"},
    ("PUT", "/api/settings"): SPLIT,
    ("POST", "/api/folders"): {"name": "A folder"},
    ("POST", "/api/sites/{site_id}/notes"): {"text": "changed", "start": "2026-12-01"},
    ("PUT", "/api/sites/{site_id}/notes/{note_id}"): {"text": "changed", "start": "2026-12-01"},
    ("PUT", "/api/sites/{site_id}/rereading"): {"on": False},
    ("POST", "/api/sites/{site_id}/moves"): {
        "moves": [{"old": "https://example.com/a", "new": "https://example.com/b"}]
    },
    ("POST", "/api/tags"): {"name": "A tag"},
    ("POST", "/api/sites/{site_id}/saved-reports"): {"report": "close-to-the-top", "name": "Another"},
    ("PUT", "/api/sites/{site_id}/followed"): {"searches": ["a search"]},
    ("PUT", "/api/sites/{site_id}/saved-reports/{saved_id}"): {"name": "changed"},
    ("POST", "/api/sites"): {"name": "A site", "home": "https://a.example/", "markets": [{"country": "AU"}]},
}


SEND = ("POST", "/api/publishing/briefs/{brief_id}/send")
FILE = ("PUT", "/api/publishing/briefs/{brief_id}/settings")


def _body(place, method: str, path: str):
    if method == "POST" and path in ("/api/workspace/delete", "/api/workspace/exports"):
        return {"workspace": str(place["a"].id), "name": "My workspace"}
    if (method, path) == ("POST", "/api/alerts/mark"):
        return {"alerts": [str(Alert.objects.get(workspace=place["a"]).id)], "status": "resolved"}
    if method in ("POST", "PUT") and re.fullmatch(r"/api/sites/{site_id}/alerts/places(/{place_id})?", path):
        hook = str(Webhook.objects.get(workspace=place["a"]).id)
        return {"kind": "webhook", "webhook": hook, "levels": ["look", "watch"]}
    if (method, path) in (SEND, FILE):
        chosen = {"connection": str(PublishConnection.objects.get(workspace=place["a"]).id)}
        return chosen | ({"status": "pending"} if (method, path) == FILE else {})
    if (method, path) == ("PUT", "/api/usage/budget"):
        return {"workspace": str(place["a"].id), "usd": 5}
    if (method, path) == ("POST", "/api/sites/{site_id}/seo-tests"):
        page = Page.objects.get(workspace=place["a"], address="https://a.example/a")
        return {"name": "x", "weeks": 4, "changed": "2026-11-10", "pages": [str(page.id)]}
    return OWN_BODIES.get((method, path))


@pytest.mark.parametrize(("method", "path"), [r for r in PRIVATE if r not in OWN_LOGIN])
def test_a_login_in_the_organization_without_access_to_a_workspace_reaches_nothing(place, method, path):
    """The test that fails if a route asks whether someone is in the organization, instead
    of asking `access` about the workspace: Nora is in it, with no workspace."""
    ids = _ids(place)
    nora = _login("nora@example.com")
    response = send(
        nora, method.lower(), _filled(path, ids) + QUERIES.get((method, path), ""), _body(place, method, path)
    )
    assert response.status_code in (403, 404), (response.status_code, response.content[:200])
    _unchanged(place, ids)


# Routes where even an owner, with these ids, is turned away for a reason of its own.
OWNER_REFUSED = {
    # Only a guest can be given a brief, and Mel is a member.
    ("PUT", "/api/briefs/{brief_id}/guests/{user_id}"),
    ("DELETE", "/api/briefs/{brief_id}/guests/{user_id}"),
    # Mel was never removed.
    ("POST", "/api/people/{user_id}/restore"),
    # The job is an import that was never made for this upload.
    ("GET", "/api/briefs/{brief_id}/draft/import/{job_id}"),
    ("GET", "/api/briefs/{brief_id}/draft/check/{job_id}"),
    # Sending a link by email needs the link itself, which only the request that made it saw.
    ("POST", "/api/invites/{invite_id}/email"),
    ("POST", "/api/people/{user_id}/reset-link/email"),
    # Adding a key asks Bing about it, and no test reaches Bing.
    ("POST", "/api/bing/keys"),
    # A download needs an archive the worker has built.
    ("GET", "/api/workspace/exports/{export_id}/download"),
}
CONTROLLED = [r for r in PRIVATE if r not in OWN_LOGIN and r not in OWNER_REFUSED]


# Routes where the owner gets past access but the fixture's rows don't suit the action.
# Each is the status that reason gives, so anything else (a 422, a 500) still fails.
CONTROL_STATUS: dict[tuple[str, str], int] = {
    ("POST", "/api/briefs/{brief_id}/draft/import"): 409,  # the draft is not empty
    ("POST", "/api/site-moves"): 404,  # there are no such sites
    ("POST", "/api/briefs/{brief_id}/duplicate"): 409,  # the brief is not finished
    ("POST", "/api/briefs/{brief_id}/pages"): 409,  # not waiting for its pages
    ("POST", "/api/briefs/{brief_id}/also"): 409,  # the same
    ("POST", "/api/briefs/{brief_id}/retry"): 409,  # it has not failed
    ("POST", "/api/briefs/{brief_id}/uploads"): 400,  # the body is not an image
    ("POST", "/api/folders"): 409,  # the fixture already has a folder by that name
    ("POST", "/api/tags"): 409,  # and a tag
    ("POST", "/api/sites"): 409,  # and a site
    ("POST", "/api/new-sites"): 409,  # the same one
    ("POST", "/api/sites/{site_id}/scores"): 400,  # its page has no target keyword
    ("POST", "/api/sites/{site_id}/optimise"): 400,  # it names no page of the site
    # The site has no Search Console figures.
    ("GET", "/api/sites/{site_id}/performance/table"): 400,
    ("GET", "/api/sites/{site_id}/performance/query"): 400,
    ("GET", "/api/sites/{site_id}/performance.csv"): 400,
    ("GET", "/api/sites/{site_id}/performance.xlsx"): 400,
    ("POST", "/api/sites/{site_id}/moves/{move_id}/together"): 409,  # they are one page already
    # Nor any from Google Analytics.
    ("GET", "/api/sites/{site_id}/visits/table"): 400,
    ("GET", "/api/sites/{site_id}/visits/page"): 400,
    ("GET", "/api/sites/{site_id}/visits.csv"): 400,
    ("GET", "/api/sites/{site_id}/not-found.csv"): 400,
    ("GET", "/api/sites/{site_id}/reports/{key}/card"): 400,
    ("GET", "/api/sites/{site_id}/performance/brand/{by}"): 400,
    ("GET", "/api/sites/{site_id}/performance/anonymized"): 400,
    ("POST", "/api/sites/{site_id}/alerts/own/try"): 400,
    ("POST", "/api/google/connect"): 409,  # the install has no Google keys
    ("POST", "/api/google/disconnect"): 409,  # and no connection
    ("POST", "/api/sites/{site_id}/search-console/automatic"): 409,  # the site has no properties
    ("PUT", "/api/sites/{site_id}/google-index/automatic"): 400,  # nor for this
    ("POST", "/api/sites/{site_id}/google-index/check"): 400,  # nor for this
    ("POST", "/api/sites/{site_id}/google-index/sitemaps"): 400,  # nor for this
    ("PUT", "/api/sites/{site_id}/web-vitals/automatic"): 400,  # the install has no key for these
    ("POST", "/api/sites/{site_id}/web-vitals/again"): 400,
    ("POST", "/api/search-console/kept/{property_id}/delete"): 409,  # nothing is kept
    ("POST", "/api/sites/{site_id}/analytics/automatic"): 409,  # the site has none of these either
    ("POST", "/api/analytics/kept/{kept_id}/delete"): 409,  # nothing is kept here either
    ("POST", "/api/bing/kept/{bing_site_id}/delete"): 409,  # a site uses it
    ("GET", "/api/sites/{site_id}/bing/performance/table"): 404,  # nothing imported
    ("GET", "/api/sites/{site_id}/bing/performance/one"): 404,  # nothing imported
    ("GET", "/api/sites/{site_id}/bing/performance.csv"): 404,
    ("GET", "/api/sites/{site_id}/bing/links/one"): 404,  # nothing imported
    ("GET", "/api/sites/{site_id}/bing/beside"): 404,
    ("POST", "/api/publishing/start"): 400,  # no site is chosen
    ("POST", "/api/publishing/finish"): 400,  # nothing was started
    SEND: 409,  # nothing is written yet
    ("GET", "/api/publishing/briefs/{brief_id}/history/{attempt_id}"): 409,  # it sent nothing
    # Nothing answers at the site's address.
    ("GET", "/api/publishing/connections/{connection_id}/terms"): 502,
    ("POST", "/api/publishing/connections/{connection_id}/terms"): 502,
    # The connection has no types of post, and nothing is linked.
    ("PUT", "/api/publishing/briefs/{brief_id}/connections/{connection_id}/link"): 409,
    ("DELETE", "/api/publishing/briefs/{brief_id}/connections/{connection_id}/link"): 409,
    ("PUT", "/api/briefs/{brief_id}/draft/facts"): 409,  # the fact id is not in this brief
    ("PUT", "/api/briefs/{brief_id}/draft/facts/choice"): 409,  # nor is this one
    ("PUT", "/api/briefs/{brief_id}/draft/facts/ignored"): 409,  # nor this one
    ("PUT", "/api/briefs/{brief_id}/draft/links-skipped"): 409,  # the page is not in its site
    ("POST", "/api/briefs/{brief_id}/versions"): 400,  # nothing is written yet
    ("POST", "/api/briefs/{brief_id}/draft/check"): 409,  # the brief is not ready
    ("PUT", "/api/briefs/{brief_id}/terms"): 409,  # the brief is not ready
    ("PATCH", "/api/briefs/{brief_id}/targets"): 409,  # nor for this
    ("PUT", "/api/briefs/{brief_id}/done"): 409,  # and only a ready brief is marked done
    # No crawler's visit has come in for the site, and no address is given.
    ("GET", "/api/sites/{site_id}/crawlers.csv"): 400,
    ("GET", "/api/sites/{site_id}/crawlers/pages"): 400,
    ("GET", "/api/sites/{site_id}/crawlers/missed"): 400,
    ("GET", "/api/sites/{site_id}/crawlers/ai"): 400,
    ("GET", "/api/sites/{site_id}/crawlers/unknown"): 400,
    ("GET", "/api/sites/{site_id}/crawlers/unknown.csv"): 400,
    ("GET", "/api/sites/{site_id}/crawlers/ai.csv"): 400,
    ("GET", "/api/sites/{site_id}/crawlers/address"): 400,
    # The site has no address to send to yet.
    ("GET", "/api/sites/{site_id}/crawler-log/senders/{what}"): 409,
    # Cloudflare can't reach this install, and there is nothing of ours there.
    ("POST", "/api/sites/{site_id}/crawler-log/cloudflare"): 409,
    ("POST", "/api/sites/{site_id}/crawler-log/cloudflare/remove"): 409,
}


@pytest.mark.parametrize(("method", "path"), CONTROLLED)
def test_the_ids_in_the_refusal_tests_are_real(place, method, path):
    """The control for the two tests below: an owner, with the same ids and bodies, gets
    past the lookup. A 403 or 404 there comes from access, not from a missing row."""
    ids = _ids(place)
    response = send(
        place["owner"],
        method.lower(),
        _filled(path, ids) + QUERIES.get((method, path), ""),
        _body(place, method, path),
    )
    expected = CONTROL_STATUS.get((method, path))
    if expected is None:
        assert response.status_code < 400, (response.status_code, response.content[:200])
    else:
        assert response.status_code == expected, (response.status_code, response.content[:200])


# A viewer keeps filters of their own, which nobody else sees. test_saved_filters.py has the rest.
VIEWERS_OWN = {
    ("POST", "/api/sites/{site_id}/saved-filters"),
    ("POST", "/api/sites/{site_id}/kept-filters"),
}


@pytest.mark.parametrize(
    ("method", "path"),
    [r for r in PRIVATE if r[0] != "GET" and r not in OWN_LOGIN and r not in VIEWERS_OWN | EACH_THEIR_OWN],
)
def test_a_viewer_changes_nothing_through_the_app(place, method, path):
    ids = _ids(place)
    vic = _login("vic@example.com")
    response = send(
        vic, method.lower(), _filled(path, ids) + QUERIES.get((method, path), ""), _body(place, method, path)
    )
    assert response.status_code in (403, 404), (response.status_code, response.content[:200])
    _unchanged(place, ids)


def test_a_viewer_reads_every_brief_but_not_links_or_people(place):
    vic = _login("vic@example.com")
    briefs = place["briefs"]
    assert vic.get("/api/session").json()["workspace"]["role"] == "viewer"
    assert {b["keyword"] for b in vic.get("/api/briefs").json()["items"]} == {
        "assigned to the guest",
        "not assigned",
    }
    assert vic.get(f"/api/briefs/{briefs['theirs'].id}").status_code == 200
    assert vic.get(f"/api/briefs/{briefs['theirs'].id}/links").status_code == 403
    assert vic.get("/api/links").status_code == 403
    assert vic.get("/api/people").status_code == 403


def test_a_guest_sees_and_changes_only_the_briefs_given_to_them(place):
    gus = _login("gus@example.com")
    briefs = place["briefs"]
    listed = gus.get("/api/briefs").json()
    assert [b["keyword"] for b in listed["items"]] == ["assigned to the guest"]
    assert listed["stats"]["briefs"] == 1
    assert gus.get(f"/api/briefs/{briefs['theirs'].id}").status_code == 404
    draft = {"doc": DOC, "revision": 0}
    assert send(gus, "put", f"/api/briefs/{briefs['mine'].id}/draft", draft).status_code == 200
    assert send(gus, "put", f"/api/briefs/{briefs['theirs'].id}/draft", draft).status_code == 404
    assert send(gus, "put", f"/api/briefs/{briefs['mine'].id}/writer-brief", draft).status_code == 200
    # Writing is all: settings, share links and new briefs are for members.
    assert send(gus, "patch", f"/api/briefs/{briefs['mine'].id}", {"title": "x"}).status_code == 403
    assert gus.get(f"/api/briefs/{briefs['mine'].id}/links").status_code == 403
    assert send(gus, "post", "/api/briefs", {"keyword": "new"}).status_code == 403
    assert gus.get("/api/people").status_code == 403


def test_the_slug_is_written_by_a_guest_and_only_read_by_a_viewer(place):
    briefs = place["briefs"]
    gus, vic = _login("gus@example.com"), _login("vic@example.com")
    path = f"/api/briefs/{briefs['mine'].id}/draft"
    current = gus.get(f"/api/briefs/{briefs['mine'].id}").json()["draft"]
    saved = send(
        gus, "put", path, {"doc": current["doc"], "revision": current["revision"], "slug": "from-a-guest"}
    )
    assert saved.status_code == 200 and saved.json()["slug"] == "from-a-guest"
    seen = vic.get(f"/api/briefs/{briefs['mine'].id}").json()["draft"]
    assert seen["slug"] == "from-a-guest"
    refused = send(
        vic, "put", path, {"doc": seen["doc"], "revision": seen["revision"], "slug": "from-a-viewer"}
    )
    assert refused.status_code == 403
    assert vic.get(f"/api/briefs/{briefs['mine'].id}").json()["draft"]["slug"] == "from-a-guest"


@pytest.mark.parametrize("who", ["owner", "admin", "member", "guest"])
def test_the_featured_image_alt_text_and_excerpt_are_written_by_everyone_who_writes(place, who):
    brief = place["briefs"]["mine"]
    person = _login(place["people"][who].email)
    current = person.get(f"/api/briefs/{brief.id}").json()["draft"]
    properties = {"excerpt": f"By {who}", "featured": {"mode": "none", "alt": f"Alt by {who}"}}
    saved = send(
        person,
        "put",
        f"/api/briefs/{brief.id}/draft",
        {"doc": current["doc"], "revision": current["revision"], "properties": properties},
    )
    assert saved.status_code == 200, saved.content
    assert saved.json()["properties"]["excerpt"] == f"By {who}"
    assert saved.json()["properties"]["featured"]["mode"] == "none"


def test_a_viewer_reads_the_page_properties_and_the_refusal_names_each_field_it_was_sent(place):
    brief = place["briefs"]["mine"]
    vic = _login("vic@example.com")
    path = f"/api/briefs/{brief.id}/draft"
    seen = vic.get(f"/api/briefs/{brief.id}").json()["draft"]
    assert seen["properties"]["featured"]["mode"] == "first"
    attempt = {
        "doc": seen["doc"],
        "revision": seen["revision"],
        "slug": "nope",
        "properties": {"excerpt": "No", "featured": {"mode": "none", "alt": "No"}},
    }
    refused = send(vic, "put", path, attempt)
    assert refused.status_code == 403
    message = refused.json()["detail"]
    for named in ("slug", "excerpt", "featured image", "featured image alt text"):
        assert named in message
    assert "were not saved" in message
    # A save of the text alone is refused as before, with nothing to name.
    plain = send(vic, "put", path, {"doc": seen["doc"], "revision": seen["revision"]})
    assert plain.status_code == 403 and "not saved" not in plain.json()["detail"]
    after = vic.get(f"/api/briefs/{brief.id}").json()["draft"]
    assert after["slug"] == "" and after["properties"]["excerpt"] == ""


def test_a_guest_lists_their_briefs_in_every_organization_and_opens_each(place):
    gus = _login("gus@example.com")
    mine = gus.get("/api/my-briefs").json()
    assert {(b["keyword"], b["workspace"], b["organisation"]) for b in mine} == {
        ("assigned to the guest", "My workspace", "My workspace"),
        ("the other organisation's", "Elsewhere", "Other organisation"),
    }
    elsewhere = place["briefs"]["elsewhere"]
    assert gus.get(f"/api/briefs/{elsewhere.id}").status_code == 404
    send(gus, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    assert gus.get(f"/api/briefs/{elsewhere.id}").status_code == 200
    assert gus.get(f"/api/briefs/{place['briefs']['mine'].id}").status_code == 404


def test_members_assign_and_unassign_guests(place):
    mel = _login("mel@example.com")
    gus = place["people"]["guest"]
    theirs = place["briefs"]["theirs"]
    listed = mel.get(f"/api/briefs/{theirs.id}/guests").json()
    assert listed == [{"id": str(gus.id), "name": gus.name, "email": gus.email, "assigned": False}]
    assert send(mel, "put", f"/api/briefs/{theirs.id}/guests/{gus.id}").json()[0]["assigned"] is True
    assert _login("gus@example.com").get(f"/api/briefs/{theirs.id}").status_code == 200
    # Only a guest can be assigned: a member already sees every brief.
    assert (
        send(mel, "put", f"/api/briefs/{theirs.id}/guests/{place['people']['viewer'].id}").status_code == 404
    )
    assert send(mel, "delete", f"/api/briefs/{theirs.id}/guests/{gus.id}").json()[0]["assigned"] is False
    assert _login("gus@example.com").get(f"/api/briefs/{theirs.id}").status_code == 404


def test_a_guest_images_are_their_briefs_only(place):
    from .test_uploads import PNG

    owner = place["owner"]
    theirs = place["briefs"]["theirs"]
    from django.core.files.uploadedfile import SimpleUploadedFile

    made = owner.post(
        f"/api/briefs/{theirs.id}/uploads",
        {"file": SimpleUploadedFile("a.png", PNG, content_type="image/png")},
        headers={"X-CSRFToken": owner.cookies["csrftoken"].value},
    )
    assert made.status_code == 201, made.content
    upload_id = made.json()["id"]
    assert owner.get(f"/api/uploads/{upload_id}").status_code == 200
    assert _login("vic@example.com").get(f"/api/uploads/{upload_id}").status_code == 200
    assert _login("gus@example.com").get(f"/api/uploads/{upload_id}").status_code == 404


# --- admins and owners ------------------------------------------------------


def test_an_admin_manages_people_but_not_owners(place):
    ada = _login("ada@example.com")
    sam = place["people"]["owner"]
    assert (
        send(ada, "post", "/api/invites", {"email": "new@example.com", "role": "viewer"}).status_code == 201
    )
    assert (
        send(ada, "post", "/api/invites", {"email": "boss@example.com", "role": "owner"}).status_code == 403
    )
    assert send(ada, "patch", f"/api/people/{sam.id}", {"role": "member"}).status_code == 403
    assert (
        send(ada, "patch", f"/api/people/{place['people']['member'].id}", {"role": "owner"}).status_code
        == 403
    )
    assert send(ada, "delete", f"/api/people/{sam.id}").status_code == 403
    assert send(ada, "post", f"/api/people/{sam.id}/reset-link").status_code == 403
    assert (
        send(
            ada, "post", "/api/workspace/delete", {"workspace": str(place["a"].id), "name": "My workspace"}
        ).status_code
        == 403
    )
    assert Membership.objects.get(user=sam).role == "owner"
    # Everything else an owner does, an admin does too.
    assert (
        send(ada, "patch", f"/api/people/{place['people']['member'].id}", {"role": "viewer"}).status_code
        == 200
    )
    assert send(ada, "post", f"/api/people/{place['people']['member'].id}/reset-link").status_code == 201
    assert send(ada, "post", "/api/workspace/exports", {"workspace": str(place["a"].id)}).status_code == 202
    assert (
        send(
            ada, "put", "/api/settings", {"score_split": {"coverage": 60, "usage": 15, "structure": 25}}
        ).status_code
        == 200
    )
    assert send(ada, "post", "/api/automation/tokens", {"name": "admin's"}).status_code == 201


def test_a_member_changes_briefs_but_not_people_or_settings(place):
    mel = _login("mel@example.com")
    assert mel.get("/api/people").status_code == 200
    assert send(mel, "post", "/api/invites", {"email": "new@example.com"}).status_code == 403
    assert (
        send(
            mel, "put", "/api/settings", {"score_split": {"coverage": 60, "usage": 15, "structure": 25}}
        ).status_code
        == 403
    )
    assert send(mel, "post", "/api/automation/tokens", {"name": "mine"}).status_code == 403
    assert (
        send(mel, "patch", f"/api/briefs/{place['briefs']['theirs'].id}", {"title": "Mine"}).status_code
        == 200
    )


def test_changing_someones_role_changes_what_they_can_do_at_once(place):
    owner = place["owner"]
    mel_id = place["people"]["member"].id
    mel = _login("mel@example.com")
    theirs = place["briefs"]["theirs"]
    assert send(owner, "patch", f"/api/people/{mel_id}", {"role": "viewer"}).json()["role"] == "viewer"
    assert send(mel, "patch", f"/api/briefs/{theirs.id}", {"title": "x"}).status_code == 403
    assert send(owner, "patch", f"/api/people/{mel_id}", {"role": "guest"}).status_code == 200
    assert mel.get(f"/api/briefs/{theirs.id}").status_code == 404
    assert send(owner, "patch", f"/api/people/{mel_id}", {"role": "admin"}).status_code == 200
    assert mel.get(f"/api/briefs/{place['briefs']['in_b'].id}").status_code == 404  # still working in A
    assert send(mel, "post", "/api/session/workspace", {"workspace": str(place["b"].id)}).status_code == 200


def test_the_people_list_shows_each_persons_role_in_this_workspace(place):
    people = place["owner"].get("/api/people").json()
    assert {p["email"]: p["role"] for p in people["members"]} == {
        "sam@example.com": "owner",
        "ada@example.com": "admin",
        "mel@example.com": "member",
        "vic@example.com": "viewer",
        "gus@example.com": "guest",
    }
    assert (people["can_manage"], people["can_own"], people["my_role"]) == (True, True, "owner")


# --- reset links ------------------------------------------------------------


def test_no_reset_link_for_a_login_that_also_belongs_to_another_organization(place):
    owner = place["owner"]
    gus = place["people"]["guest"]
    refused = send(owner, "post", f"/api/people/{gus.id}/reset-link")
    assert refused.status_code == 409
    assert "reset_link command" in refused.json()["detail"]
    olive = _login("olive@example.com")
    send(olive, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    assert send(olive, "post", f"/api/people/{gus.id}/reset-link").status_code == 409
    assert not ResetLink.objects.exists()
    # The server's command still can.
    call_command("reset_link", "gus@example.com", stdout=StringIO())
    assert ResetLink.objects.filter(user=gus, created_by=None).count() == 1


def test_a_reset_link_made_in_the_app_stops_working_if_the_login_joins_another_organization(place):
    owner = place["owner"]
    mel = place["people"]["member"]
    token = send(owner, "post", f"/api/people/{mel.id}/reset-link").json()["token"]
    assert Client().get(f"/api/access/reset/{token}").status_code == 200
    _person(
        "mel@example.com",
        Organisation.objects.get(name="Other organisation"),
        e=(place["elsewhere"], "viewer"),
    )
    assert Client().get(f"/api/access/reset/{token}").status_code == 404
    used = send(Client(enforce_csrf_checks=True), "post", f"/api/access/reset/{token}", NEW_PASSWORD)
    assert used.status_code == 404
    assert User.objects.get(id=mel.id).check_password(PASSWORD)


def test_making_a_reset_link_ends_only_this_organizations_links(place):
    """The same login, with a link from another organization (as one made there before
    they left it would be)."""
    mel = place["people"]["member"]
    other = ResetLink.objects.create(
        workspace=place["elsewhere"],
        user=mel,
        token_hash=new_link_token()[1],
        expires=timezone.now() + timedelta(hours=1),
    )
    send(place["owner"], "post", f"/api/people/{mel.id}/reset-link")
    send(place["owner"], "post", f"/api/people/{mel.id}/reset-link")
    assert ResetLink.objects.filter(user=mel, workspace=place["a"], used__isnull=True).count() == 1
    other.refresh_from_db()
    assert other.used is None


# --- removing, restoring, leaving -------------------------------------------


def test_a_sole_owner_cannot_leave_or_be_removed_while_others_remain(place):
    owner = place["owner"]
    sam = place["people"]["owner"]
    assert send(owner, "post", "/api/leave").status_code == 409
    assert send(owner, "delete", f"/api/people/{sam.id}").status_code == 409
    ada = _login("ada@example.com")
    assert send(ada, "delete", f"/api/people/{sam.id}").status_code == 403
    assert Membership.objects.get(user=sam).suspended is None
    # With a second owner, either can go.
    assert (
        send(owner, "patch", f"/api/people/{place['people']['admin'].id}", {"role": "owner"}).status_code
        == 200
    )
    assert send(owner, "post", "/api/leave").status_code == 204
    assert owner.get("/api/session").json()["user"] is None


def test_removing_someone_suspends_them_and_restoring_brings_them_back(place):
    owner = place["owner"]
    mel = place["people"]["member"]
    session = _login("mel@example.com")
    assert send(owner, "delete", f"/api/people/{mel.id}").status_code == 204
    assert session.get("/api/briefs").status_code == 401
    people = owner.get("/api/people").json()
    assert "mel@example.com" not in {p["email"] for p in people["members"]}
    assert [p["email"] for p in people["removed"]] == ["mel@example.com"]
    mel.refresh_from_db()
    assert not mel.is_active
    # Their name stays on their work.
    assert Membership.objects.get(user=mel).suspended is not None
    restored = send(owner, "post", f"/api/people/{mel.id}/restore")
    assert restored.json()["role"] == "member"
    # The same password, but none of the old sessions.
    assert session.get("/api/briefs").status_code == 401
    assert _login("mel@example.com").get("/api/briefs").status_code == 200


def test_removing_someone_turns_off_what_they_made(place):
    owner = place["owner"]
    ada = place["people"]["admin"]
    token, secret = ApiToken.issue(place["a"], "ada's", ada)
    hook = Webhook.objects.create(
        workspace=place["a"], url="https://receiver.example/", secret="x", created_by=ada
    )
    assert send(owner, "delete", f"/api/people/{ada.id}").status_code == 204
    token.refresh_from_db()
    hook.refresh_from_db()
    assert token.revoked is not None and hook.revoked is not None
    assert Client().get("/api/v1/me", headers=bearer(secret)).status_code == 401


def test_an_admin_cannot_restore_an_owner(place):
    owner = place["owner"]
    ada = place["people"]["admin"]
    send(owner, "patch", f"/api/people/{ada.id}", {"role": "owner"})
    send(owner, "delete", f"/api/people/{ada.id}")
    send(owner, "patch", f"/api/people/{place['people']['member'].id}", {"role": "admin"})
    mel = _login("mel@example.com")
    assert send(mel, "post", f"/api/people/{ada.id}/restore").status_code == 403


def test_someone_removed_in_one_organization_keeps_the_other(place):
    owner = place["owner"]
    gus = place["people"]["guest"]
    session = _login("gus@example.com")
    assert send(owner, "delete", f"/api/people/{gus.id}").status_code == 204
    gus.refresh_from_db()
    assert gus.is_active
    assert session.get("/api/session").json()["workspace"]["name"] == "Elsewhere"
    assert session.get(f"/api/briefs/{place['briefs']['mine'].id}").status_code == 404


def test_after_ninety_days_a_removal_is_final(place):
    owner = place["owner"]
    mel, vic = place["people"]["member"], place["people"]["viewer"]
    # Vic wrote a brief, so her login stays to keep her name on it.
    _brief(place["a"], "vic's", by=vic)
    # A pinned site is nobody else's, so it keeps no login.
    site = Site.objects.create(workspace=place["a"], name="Pinned", home="https://example.com/")
    SiteChoice.objects.create(workspace=place["a"], site=site, user=mel, pinned=True)
    OverviewLayout.objects.create(workspace=place["a"], user=mel, boxes=[])
    private = GroupOfSites.objects.create(workspace=place["a"], name="Mel's", owner=mel)
    GroupedSite.objects.create(workspace=place["a"], group=private, site=site)
    shared = GroupOfSites.objects.create(workspace=place["a"], name="Ours", owner=mel, shared=True)
    for person in (mel, vic):
        send(owner, "delete", f"/api/people/{person.id}")
    Membership.objects.filter(user__in=[mel, vic]).update(suspended=timezone.now() - timedelta(days=91))
    assert send(owner, "post", f"/api/people/{mel.id}/restore").status_code == 404
    assert purge_suspended() == 2
    assert not Membership.objects.filter(user__in=[mel, vic]).exists()
    assert not WorkspaceAccess.objects.filter(membership__user__in=[mel, vic]).exists()
    assert not User.objects.filter(id=mel.id).exists()
    assert User.objects.get(id=vic.id).is_active is False
    assert list(GroupOfSites.objects.values_list("id", "owner")) == [(shared.id, None)]
    assert purge_suspended() == 0


# --- invites ----------------------------------------------------------------


def test_an_invite_to_an_existing_login_asks_them_to_sign_in(place):
    olive = _login("olive@example.com")
    send(olive, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    token = send(olive, "post", "/api/invites", {"email": "mel@example.com", "role": "viewer"}).json()[
        "token"
    ]
    preview = Client().get(f"/api/access/invite/{token}").json()
    assert (preview["has_login"], preview["signed_in"], preview["role"]) == (True, False, "viewer")
    stranger = Client(enforce_csrf_checks=True)
    refused = send(
        stranger, "post", f"/api/access/invite/{token}", {"name": "Not Mel", "password": "a new passphrase!"}
    )
    assert refused.status_code == 409
    assert User.objects.get(email="mel@example.com").check_password(PASSWORD)
    mel = _login("mel@example.com")
    accepted = send(mel, "post", f"/api/access/invite/{token}", {})
    assert accepted.status_code == 200, accepted.content
    assert accepted.json()["workspace"] == {
        "id": str(place["elsewhere"].id),
        "name": "Elsewhere",
        "role": "viewer",
    }
    # Still a member of the first organization, and the password is untouched.
    assert access.role_in(place["people"]["member"].pk, place["a"]) == "member"
    assert User.objects.get(email="mel@example.com").check_password(PASSWORD)


def test_an_invite_gives_a_workspace_role(place):
    owner = place["owner"]
    for role in ("viewer", "guest", "admin"):
        token = send(owner, "post", "/api/invites", {"email": f"{role}@new.example", "role": role}).json()[
            "token"
        ]
        client = Client(enforce_csrf_checks=True)
        joined = send(
            client, "post", f"/api/access/invite/{token}", {"name": role, "password": "a new passphrase!"}
        )
        assert joined.json()["workspace"]["role"] == role


def test_someone_already_here_cannot_be_invited_again(place):
    owner = place["owner"]
    assert send(owner, "post", "/api/invites", {"email": "vic@example.com"}).status_code == 409
    # In the organization but not this workspace: an invite gives them this one.
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    token = send(owner, "post", "/api/invites", {"email": "vic@example.com", "role": "member"}).json()[
        "token"
    ]
    vic = _login("vic@example.com")
    assert send(vic, "post", f"/api/access/invite/{token}", {}).json()["workspace"]["role"] == "member"
    assert access.role_in(place["people"]["viewer"].pk, place["a"]) == "viewer"


# --- tokens, webhooks and jobs ----------------------------------------------


def test_a_token_acts_as_its_maker_can_now(place):
    ada = place["people"]["admin"]
    _, secret = ApiToken.issue(place["a"], "ada's", ada)
    headers = bearer(secret)
    api = Client()
    owner = place["owner"]
    send(owner, "patch", f"/api/people/{ada.id}", {"role": "viewer"})
    assert api.get("/api/v1/briefs", headers=headers).json()["total"] == 2
    made = api.post("/api/v1/briefs", {"keyword": "new"}, content_type="application/json", headers=headers)
    assert made.status_code == 403
    send(owner, "patch", f"/api/people/{ada.id}", {"role": "guest"})
    assert api.get("/api/v1/briefs", headers=headers).json()["total"] == 0
    assert api.get(f"/api/v1/briefs/{place['briefs']['theirs'].id}", headers=headers).status_code == 404
    # Removing their access to the workspace ends the token (#212).
    WorkspaceAccess.objects.filter(membership__user=ada).delete()
    assert api.get("/api/v1/me", headers=headers).status_code == 401


def test_a_webhook_stops_when_its_maker_can_no_longer_see_every_brief(place, sent):  # noqa: F811
    ada = place["people"]["admin"]
    Webhook.objects.create(
        workspace=place["a"],
        url="https://receiver.example/",
        secret="x",
        events=["brief.ready"],
        created_by=ada,
    )
    send(place["owner"], "patch", f"/api/people/{ada.id}", {"role": "guest"})
    from publicapi import webhooks

    brief, _ = sample.install(place["a"], ada)
    webhooks.queue_event(place["a"], "brief.ready", brief)
    call_command("runworker", "--once")
    assert list(WebhookDelivery.objects.values_list("status", flat=True)) == ["failed"]
    assert sent == []


def test_a_build_queued_by_someone_since_made_a_viewer_fails(place):
    mel = _login("mel@example.com")
    made = send(mel, "post", "/api/briefs", {"keyword": "sourdough starter"})
    assert made.status_code == 201
    send(place["owner"], "patch", f"/api/people/{place['people']['member'].id}", {"role": "viewer"})
    job = Job.objects.get(payload__brief_id=made.json()["id"])
    assert jobs.run_next()
    job.refresh_from_db()
    assert (job.status, job.error) == ("failed", jobs.NO_ACCESS)


# --- the upgrade ------------------------------------------------------------

BEFORE = [("accounts", "0006_user_session_epoch")]


def _migrate(to=None) -> None:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(to or executor.loader.graph.leaf_nodes())


def test_an_upgraded_install_keeps_everyones_access_exactly_as_before():
    _migrate(BEFORE)
    try:
        with connection.cursor() as cursor:
            org, ws = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
            cursor.execute(
                "INSERT INTO accounts_organisation (id, name, created) VALUES (%s, 'Org', now())", [org]
            )
            cursor.execute(
                "INSERT INTO accounts_workspace (id, organisation_id, name, created, score_coverage,"
                " score_usage, score_structure) VALUES (%s, %s, 'Ws', now(), 65, 10, 25)",
                [ws, org],
            )
            people = {}
            for email, role in (
                ("o1@x.example", "owner"),
                ("o2@x.example", "owner"),
                ("m@x.example", "member"),
            ):
                user = User.objects.create_user(email, PASSWORD)
                people[email] = user
                cursor.execute(
                    "INSERT INTO accounts_membership (user_id, organisation_id, role, created)"
                    " VALUES (%s, %s, %s, now())",
                    [user.id, org, role],
                )
            gone = User.objects.create_user("gone@x.example", PASSWORD)
            User.objects.filter(id=gone.id).update(is_active=False)
    finally:
        _migrate()
    workspace = Workspace.objects.get(id=ws)
    assert {email: access.role_in(u.pk, workspace) for email, u in people.items()} == {
        "o1@x.example": "owner",
        "o2@x.example": "owner",
        "m@x.example": "member",
    }
    assert access.role_in(gone.pk, workspace) is None
    assert WorkspaceAccess.objects.count() == 1


@pytest.fixture
def plain():
    """What 1.1 could hold: an owner, and a member of every workspace."""
    org = Organisation.objects.create(name="Org")
    a = Workspace.objects.create(organisation=org, name="A")
    b = Workspace.objects.create(organisation=org, name="B")
    member_of(User.objects.create_user("o@x.example", PASSWORD), org, role="owner")
    member = member_of(User.objects.create_user("m@x.example", PASSWORD), org)
    return {"a": a, "b": b, "member": member}


def _admin(plain):
    Membership.objects.filter(id=plain["member"].id).update(role="admin")


def _viewer(plain):
    WorkspaceAccess.objects.filter(membership=plain["member"], workspace=plain["a"]).update(role="viewer")


def _removed(plain):
    Membership.objects.filter(id=plain["member"].id).update(suspended=timezone.now())


def _in_one_workspace_only(plain):
    # 1.1 would let them into B.
    WorkspaceAccess.objects.filter(membership=plain["member"], workspace=plain["b"]).delete()


def _live_viewer_invite(plain):
    Invite.objects.create(
        workspace=plain["a"],
        email="new@example.com",
        role="viewer",
        token_hash=new_link_token()[1],
        expires=timezone.now() + timedelta(days=1),
    )


def test_going_back_works_when_everyone_has_what_11_would_give_them(plain):
    try:
        _migrate(BEFORE)
    finally:
        _migrate()
    assert access.role_in(plain["member"].user_id, plain["b"]) == "member"


@pytest.mark.parametrize("change", [_admin, _viewer, _removed, _in_one_workspace_only, _live_viewer_invite])
def test_going_back_is_refused_once_anyone_would_gain_access_by_it(plain, change):
    change(plain)
    try:
        with pytest.raises(RuntimeError, match="more access"):
            _migrate(BEFORE)
    finally:
        _migrate()


# --- one place for access ---------------------------------------------------

# Modules that change memberships themselves, and why each may read them.
MAY_READ_MEMBERSHIPS = {
    "accounts/access.py": "the access function itself",
    "accounts/api.py": "invites, roles, removal and leaving change memberships, under lock",
    "accounts/models.py": "defines them",
    "accounts/setup.py": "makes the first owner",
    "workspaces/delete.py": "deletes them with the workspace",
    "workspaces/removed.py": "deletes them 90 days after a removal",
    "workspaces/archive.py": "writes people.json",
    "publicapi/tokens.py": "revokes a removed person's tokens",
    "publicapi/webhooks.py": "turns off a removed person's webhooks",
    "publicapi/apps.py": "connects those two",
    "publishing/lost.py": "stops a removed person's connections",
    "publishing/apps.py": "connects that",
}
NAMES = {"Membership", "WorkspaceAccess", "BriefAssignment", "memberships", "workspace_for"}


def test_only_the_access_function_decides_who_may_do_what():
    """A route, job, export or webhook that read memberships itself could let in someone
    who is in the organization but not the workspace. Only these modules may."""
    offenders = []
    for path in sorted(BACKEND.glob("*/**/*.py")):
        relative = path.relative_to(BACKEND).as_posix()
        if (
            relative.startswith(("tests/", ".venv/"))
            or "/migrations/" in relative
            or relative in MAY_READ_MEMBERSHIPS
        ):
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            name = (
                node.id
                if isinstance(node, ast.Name)
                else node.attr
                if isinstance(node, ast.Attribute)
                else None
            )
            if name in NAMES:
                offenders.append(f"{relative}:{node.lineno} {name}")
            if isinstance(node, ast.alias) and node.name in NAMES:
                offenders.append(f"{relative}:{node.lineno} imports {node.name}")
    assert offenders == []


# --- access that changes while a request is under way ----------------------


def _then_viewer(original, user: User, workspace: Workspace):
    """`original`, after which the person is a viewer: as if an owner changed their role
    while the request was on its way from its first access check to the write."""

    def wrapped(*args, **kwargs):
        result = original(*args, **kwargs)
        WorkspaceAccess.objects.filter(membership__user=user, workspace=workspace).update(role="viewer")
        return result

    return wrapped


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("put", "/api/briefs/{brief}/draft", {"doc": DOC, "revision": 0}),
        ("put", "/api/briefs/{brief}/writer-brief", {"doc": DOC, "revision": 0}),
        ("patch", "/api/briefs/{brief}", {"title": "changed"}),
        ("post", "/api/briefs/{brief}/links", {}),
        ("delete", "/api/briefs/{brief}", None),
    ],
)
def test_a_brief_write_refuses_someone_demoted_while_it_waited(place, monkeypatch, method, path, body):
    brief = place["briefs"]["theirs"]
    mel = _login("mel@example.com")
    monkeypatch.setattr(
        briefs_api, "_allowed_on", _then_viewer(briefs_api._allowed_on, place["people"]["member"], place["a"])
    )
    response = send(mel, method, path.format(brief=brief.id), body)
    assert response.status_code == 403, response.content
    brief.refresh_from_db()
    assert brief.title == ""
    assert Draft.objects.get(brief=brief).revision == 0
    assert not ShareLink.objects.filter(brief=brief).exists()


@pytest.mark.parametrize("what", ["brief", "folder"])
def test_a_new_brief_or_folder_refuses_someone_demoted_while_it_waited(place, monkeypatch, what):
    # One request each: the demotion lands after that request's first check, not before it.
    mel = _login("mel@example.com")
    member = place["people"]["member"]
    if what == "brief":
        monkeypatch.setattr(people_api, "allowed", _then_viewer(people_api.allowed, member, place["a"]))
        assert send(mel, "post", "/api/briefs", {"keyword": "a new keyword"}).status_code == 403
    else:
        monkeypatch.setattr(groups, "allowed", _then_viewer(groups.allowed, member, place["a"]))
        assert send(mel, "post", "/api/folders", {"name": "A folder"}).status_code == 403
    assert Brief.objects.filter(workspace=place["a"]).count() == 2
    assert not Folder.objects.exists()


def test_a_token_whose_maker_was_demoted_while_it_waited_makes_no_brief(place, monkeypatch):
    mel = place["people"]["member"]
    _, secret = ApiToken.issue(place["a"], "mel's", mel)
    monkeypatch.setattr(publicapi_api, "_may", _then_viewer(publicapi_api._may, mel, place["a"]))
    made = Client().post(
        "/api/v1/briefs", {"keyword": "new"}, content_type="application/json", headers=bearer(secret)
    )
    assert made.status_code == 403, made.content
    assert Brief.objects.filter(workspace=place["a"]).count() == 2


def test_a_guest_token_lists_no_folders_or_tags(place):
    _, secret = ApiToken.issue(place["a"], "gus's", place["people"]["guest"])
    for path in ("/api/v1/folders", "/api/v1/tags"):
        assert Client().get(path, headers=bearer(secret)).status_code == 403


def test_a_write_from_a_tab_showing_another_workspace_is_refused(place):
    owner = place["owner"]
    a = str(place["a"].id)
    # Another tab moved the session to B; this tab still shows A.
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    refused = owner.post(
        "/api/leave",
        content_type="application/json",
        headers={"X-CSRFToken": owner.cookies["csrftoken"].value, "X-Workspace": a},
    )
    # 412, not the 409 a sole owner leaving would get: refused for the workspace, before anything else.
    assert refused.status_code == 412
    assert refused.json()["detail"] == people_api.MOVED
    made = owner.post(
        "/api/folders",
        data='{"name": "Meant for A"}',
        content_type="application/json",
        headers={"X-CSRFToken": owner.cookies["csrftoken"].value, "X-Workspace": a},
    )
    assert made.status_code == 412
    assert not Folder.objects.exists()
    # Reads too: the tab would show B's data as A's, and save it back to A later.
    assert owner.get("/api/settings", headers={"X-Workspace": a}).status_code == 412
    # A request naming no workspace (an image, an API client) is answered from B.
    assert owner.get("/api/briefs").status_code == 200
    # A write naming the workspace it is in goes ahead.
    made = owner.post(
        "/api/folders",
        data='{"name": "Meant for B"}',
        content_type="application/json",
        headers={"X-CSRFToken": owner.cookies["csrftoken"].value, "X-Workspace": str(place["b"].id)},
    )
    assert made.status_code == 201
    assert Folder.objects.get().workspace_id == place["b"].id


# --- invites and reset links, round two --------------------------------------


def test_a_switched_off_login_cannot_be_taken_over_through_an_invite(place):
    owner = place["owner"]
    vic = place["people"]["viewer"]
    assert send(owner, "delete", f"/api/people/{vic.id}").status_code == 204
    assert User.objects.get(id=vic.id).is_active is False
    olive = _login("olive@example.com")
    send(olive, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    token = send(olive, "post", "/api/invites", {"email": "vic@example.com", "role": "member"}).json()[
        "token"
    ]
    stranger = Client(enforce_csrf_checks=True)
    refused = send(
        stranger, "post", f"/api/access/invite/{token}", {"name": "Not Vic", "password": "a new passphrase!"}
    )
    assert refused.status_code == 409
    assert refused.json()["detail"] == people_api.SWITCHED_OFF
    vic = User.objects.get(id=vic.id)
    assert vic.check_password(PASSWORD) and not vic.is_active
    assert not Membership.objects.filter(user=vic, organisation=place["elsewhere"].organisation).exists()


def test_an_admins_reset_link_ends_when_the_person_becomes_an_owner(place):
    ada = _login("ada@example.com")
    mel = place["people"]["member"]
    token = send(ada, "post", f"/api/people/{mel.id}/reset-link").json()["token"]
    Membership.objects.filter(user=mel).update(role="owner")
    assert Client().get(f"/api/access/reset/{token}").status_code == 404
    used = send(
        Client(enforce_csrf_checks=True),
        "post",
        f"/api/access/reset/{token}",
        {"password": "a new passphrase!"},
    )
    assert used.status_code == 404
    assert User.objects.get(id=mel.id).check_password(PASSWORD)


def test_an_admins_reset_link_ends_when_the_admin_is_removed(place):
    ada = _login("ada@example.com")
    mel = place["people"]["member"]
    token = send(ada, "post", f"/api/people/{mel.id}/reset-link").json()["token"]
    assert send(place["owner"], "delete", f"/api/people/{place['people']['admin'].id}").status_code == 204
    used = send(
        Client(enforce_csrf_checks=True),
        "post",
        f"/api/access/reset/{token}",
        {"password": "a new passphrase!"},
    )
    assert used.status_code == 404
    assert User.objects.get(id=mel.id).check_password(PASSWORD)


def test_an_invite_accepted_by_a_session_from_before_a_password_reset_is_refused(place, monkeypatch):
    """The session was signed in when the request started; a reset landed before the
    accept took its locks."""
    olive = _login("olive@example.com")
    send(olive, "post", "/api/session/workspace", {"workspace": str(place["elsewhere"].id)})
    token = send(olive, "post", "/api/invites", {"email": "mel@example.com", "role": "viewer"}).json()[
        "token"
    ]
    mel = _login("mel@example.com")
    hold = people_api.hold_workspace
    reached = []

    def reset():
        user = User.objects.get(email="mel@example.com")
        user.set_password("someone else's passphrase")
        user.save()

    def then_reset(workspace_id):
        # Past the first look at who is signed in, inside the accept's transaction, before
        # the login is locked: a reset on another connection lands while the accept waits.
        from .test_workspace_export_delete_edges import _in_thread

        reached.append(workspace_id)
        thread, result = _in_thread(reset)
        thread.join(timeout=30)
        assert "error" not in result, result
        return hold(workspace_id)

    monkeypatch.setattr(people_api, "hold_workspace", then_reset)
    refused = send(mel, "post", f"/api/access/invite/{token}", {})
    assert refused.status_code == 409, refused.content
    assert reached, "refused before the locks, so the check under them was not reached"
    assert access.role_in(place["people"]["member"].pk, place["elsewhere"]) is None


def test_an_admin_can_replace_an_owners_invite_once_it_has_expired(place):
    owner = place["owner"]
    made = send(owner, "post", "/api/invites", {"email": "new@example.com", "role": "owner"})
    assert made.status_code == 201, made.content
    old = Invite.objects.get(email="new@example.com")
    assert old.role == "owner"
    Invite.objects.filter(id=old.id).update(expires=timezone.now() - timedelta(minutes=1))
    ada = _login("ada@example.com")
    made = send(ada, "post", "/api/invites", {"email": "new@example.com", "role": "member"})
    assert made.status_code == 201, made.content
    assert Invite.objects.get(email="new@example.com", revoked__isnull=True).role == "member"
    old.refresh_from_db()
    assert old.revoked is not None


def test_an_admin_cannot_replace_an_owners_invite(place):
    owner = place["owner"]
    send(owner, "post", "/api/invites", {"email": "new@example.com", "role": "owner"})
    ada = _login("ada@example.com")
    assert (
        send(ada, "post", "/api/invites", {"email": "new@example.com", "role": "member"}).status_code == 403
    )
    assert Invite.objects.get(email="new@example.com", revoked__isnull=True).role == "owner"


def test_only_one_invite_per_email_is_ever_live(place):
    owner = place["owner"]
    first = send(owner, "post", "/api/invites", {"email": "new@example.com", "role": "viewer"})
    second = send(owner, "post", "/api/invites", {"email": "new@example.com", "role": "member"})
    assert (first.status_code, second.status_code) == (201, 201)
    live = Invite.objects.filter(email="new@example.com", revoked__isnull=True, accepted__isnull=True)
    # The newer one replaced the older.
    assert list(live.values_list("role", flat=True)) == ["member"]
    from django.db import IntegrityError, transaction

    with pytest.raises(IntegrityError), transaction.atomic():
        hold_workspace(place["a"].id)
        Invite.objects.create(
            workspace=place["a"],
            email="new@example.com",
            role="viewer",
            token_hash=new_link_token()[1],
            expires=timezone.now() + timedelta(days=1),
        )


def test_a_second_invite_cannot_change_the_role_of_someone_already_in(place):
    owner = place["owner"]
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    one = send(owner, "post", "/api/invites", {"email": "vic@example.com", "role": "viewer"}).json()["token"]
    # Once they are in, another link to the same workspace (one made by hand here, as one
    # left over from before would be) cannot be used to change the role the first gave.
    vic = _login("vic@example.com")
    assert send(vic, "post", f"/api/access/invite/{one}", {}).status_code == 200
    two = Invite.objects.create(
        workspace=place["b"],
        email="vic@example.com",
        role="member",
        token_hash=(token := new_link_token())[1],
        expires=timezone.now() + timedelta(days=1),
        created_by=place["people"]["admin"],
    )
    refused = send(vic, "post", f"/api/access/invite/{token[0]}", {})
    assert refused.status_code == 409, refused.content
    assert access.role_in(place["people"]["viewer"].pk, place["b"]) == "viewer"
    two.refresh_from_db()
    assert two.accepted is None


@pytest.mark.parametrize("kind", ["invite", "reset"])
def test_a_link_opened_in_a_fresh_browser_can_be_used_there(place, kind):
    """No earlier visit set the CSRF cookie: opening the link must."""
    owner = place["owner"]
    if kind == "invite":
        token = send(owner, "post", "/api/invites", {"email": "new@example.com", "role": "viewer"}).json()[
            "token"
        ]
        path, body = f"/api/access/invite/{token}", {"name": "New", "password": "a new passphrase!"}
    else:
        mel = place["people"]["member"]
        token = send(owner, "post", f"/api/people/{mel.id}/reset-link").json()["token"]
        path, body = f"/api/access/reset/{token}", {"password": "a new passphrase!"}
    browser = Client(enforce_csrf_checks=True)
    assert browser.get(path).status_code == 200
    used = browser.post(
        path,
        data=json.dumps(body),
        content_type="application/json",
        headers={"X-CSRFToken": browser.cookies["csrftoken"].value},
    )
    assert used.status_code == 200, used.content


# --- removing and restoring, round two ---------------------------------------


def test_someone_removed_from_another_workspace_is_restored_from_that_one(place):
    owner = place["owner"]
    nel = _person("nel@example.com", place["a"].organisation, b=(place["b"], "member"))
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    assert send(owner, "delete", f"/api/people/{nel.id}").status_code == 204
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["a"].id)})
    assert nel.email not in {p["email"] for p in owner.get("/api/people").json()["removed"]}
    assert send(owner, "post", f"/api/people/{nel.id}/restore").status_code == 404
    assert Membership.objects.get(user=nel).suspended is not None
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    assert send(owner, "post", f"/api/people/{nel.id}/restore").json()["role"] == "member"


def test_deleting_one_workspace_is_not_stopped_by_access_rows_in_a_sibling(place):
    owner = place["owner"]
    WorkspaceAccess.objects.create(
        workspace=place["b"],
        membership=Membership.objects.get(user=place["people"]["member"]),
        role="viewer",
    )
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    deleted = send(
        owner, "post", "/api/workspace/delete", {"workspace": str(place["b"].id), "name": "Workspace B"}
    )
    assert deleted.status_code == 204, deleted.content
    assert WorkspaceAccess.objects.filter(workspace=place["a"]).count() == 3
    assert BriefAssignment.objects.filter(workspace=place["a"]).count() == 1


def test_an_export_asked_for_by_someone_since_demoted_is_not_made(place):
    ada = _login("ada@example.com")
    made = send(
        ada, "post", "/api/workspace/exports", {"workspace": str(place["a"].id), "name": "My workspace"}
    )
    assert made.status_code == 202, made.content
    Membership.objects.filter(user=place["people"]["admin"]).update(role="member")
    WorkspaceAccess.objects.create(
        workspace=place["a"], membership=Membership.objects.get(user=place["people"]["admin"]), role="member"
    )
    call_command("runworker", "--once")
    export = WorkspaceExport.objects.get(id=made.json()["id"])
    assert (export.status, export.error) == ("failed", exports.NO_LONGER)
    job = Job.objects.get(kind=exports.JOB_KIND, payload__export_id=str(export.id))
    assert (job.status, job.error) == ("failed", exports.NO_LONGER)
    assert not ExportPart.objects.filter(export_id=export.id).exists()


def test_two_owners_deleting_sibling_workspaces_at_once_both_finish(place, monkeypatch):
    """Each delete holds its own workspace first. Neither may then wait for the other's."""
    import threading

    from django.db import connection

    from workspaces import api as workspaces_api

    both_hold_their_own = threading.Barrier(2, timeout=10)
    original = workspaces_api._lock_members

    def after_both_hold(workspace, **kwargs):
        both_hold_their_own.wait()
        return original(workspace, **kwargs)

    monkeypatch.setattr(workspaces_api, "_lock_members", after_both_hold)
    _person("otto@example.com", place["a"].organisation, "owner")
    sessions = {}
    for key, name, email in (("a", "My workspace", OWNER["email"]), ("b", "Workspace B", "otto@example.com")):
        client = _login(email)
        send(client, "post", "/api/session/workspace", {"workspace": str(place[key].id)})
        sessions[key] = (client, {"workspace": str(place[key].id), "name": name})
    results = {}

    def delete(key):
        client, body = sessions[key]
        try:
            results[key] = send(client, "post", "/api/workspace/delete", body).status_code
        finally:
            connection.close()

    threads = [threading.Thread(target=delete, args=(k,)) for k in sessions]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert results == {"a": 204, "b": 204}
    assert not Workspace.objects.filter(id__in=[place["a"].id, place["b"].id]).exists()


def test_two_invites_for_one_new_email_accepted_at_once_make_one_login(place, monkeypatch):
    import threading

    from django.db import connection

    owner = place["owner"]
    tokens = []
    for key in ("a", "b"):
        send(owner, "post", "/api/session/workspace", {"workspace": str(place[key].id)})
        made = send(owner, "post", "/api/invites", {"email": "new@example.com", "role": "member"})
        tokens.append(made.json()["token"])
    both_checked = threading.Barrier(2, timeout=10)
    original = people_api._login_of

    def then_wait(email):
        found = original(email)
        both_checked.wait()
        return found

    monkeypatch.setattr(people_api, "_login_of", then_wait)
    statuses = []
    details = {}

    def accept(token):
        try:
            browser = Client(enforce_csrf_checks=True)
            body = {"name": "New", "password": "a new passphrase!"}
            response = send(browser, "post", f"/api/access/invite/{token}", body)
            statuses.append(response.status_code)
            details[token] = response.json().get("detail")
        finally:
            connection.close()

    threads = [threading.Thread(target=accept, args=(t,)) for t in tokens]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    # The second finds the login the first made, and is asked to sign in as it.
    assert sorted(statuses) == [200, 409]
    assert User.objects.filter(email="new@example.com").count() == 1
    [left] = [t for t, detail in details.items() if detail]
    assert details[left] == "This email already has a login. Sign in as new@example.com to accept."
    # Signed in as that login, the link left over still works.
    monkeypatch.undo()
    signed_in = Client(enforce_csrf_checks=True)
    login = {"email": "new@example.com", "password": "a new passphrase!"}
    assert send(signed_in, "post", "/api/login", login).status_code == 200
    assert send(signed_in, "post", f"/api/access/invite/{left}", {}).status_code == 200


def test_deleting_the_only_workspace_of_someone_removed_makes_the_removal_final(place):
    owner = place["owner"]
    nel = _person("nel@example.com", place["a"].organisation, b=(place["b"], "member"))
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    assert send(owner, "delete", f"/api/people/{nel.id}").status_code == 204
    named = {"workspace": str(place["b"].id), "name": "Workspace B"}
    assert send(owner, "post", "/api/workspace/delete", named).status_code == 204
    assert not Membership.objects.filter(user_id=nel.id).exists()
    assert not User.objects.filter(id=nel.id).exists()
    # Nel can be invited again, as anyone new would be.
    owner = _login(OWNER["email"])
    made = send(owner, "post", "/api/invites", {"email": "nel@example.com", "role": "member"})
    assert made.status_code == 201, made.content


@pytest.mark.no_lock_order_check
@pytest.mark.parametrize(
    "table",
    [
        '"accounts_membership"',
        "accounts_membership",
        "ACCOUNTS_MEMBERSHIP",
        "public.accounts_membership",
        '"public"."accounts_membership"',
    ],
)
def test_the_lock_guard_reads_raw_sql_as_well_as_djangos(place, table):
    """A membership locked before its workspace, written by hand, is caught however it is written."""
    from django.db import connection, transaction

    from .sqlguard import LockOrder, watching

    checker = LockOrder()
    with watching(checker), transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                f"SELECT id FROM {table} WHERE organisation_id = %s FOR UPDATE", [place["a"].organisation_id]
            )
        hold_workspace(place["a"].id)
    assert checker.problems


def _ready(brief: Brief) -> Brief:
    Brief.objects.filter(id=brief.id).update(status=Brief.Status.READY)
    return brief


def test_a_guest_marks_done_only_a_brief_given_to_them_and_a_viewer_none(place):
    briefs = place["briefs"]
    mine, theirs = _ready(briefs["mine"]), _ready(briefs["theirs"])
    gus, vic = _login("gus@example.com"), _login("vic@example.com")
    assert send(gus, "put", f"/api/briefs/{mine.id}/done", {"done": True}).status_code == 200
    assert send(gus, "put", f"/api/briefs/{theirs.id}/done", {"done": True}).status_code == 404
    assert send(vic, "put", f"/api/briefs/{theirs.id}/done", {"done": True}).status_code == 403
    assert list(Draft.objects.filter(done_at__isnull=False).values_list("brief_id", flat=True)) == [mine.id]


def test_marking_done_refuses_someone_demoted_while_it_waited(place, monkeypatch):
    from briefs import done as done_module

    brief = _ready(place["briefs"]["theirs"])
    mel = _login("mel@example.com")
    real = done_module.can_edit_draft

    def then_viewer(user_id, workspace, brief_id, *, held=False):
        if not held:
            WorkspaceAccess.objects.filter(
                membership__user=place["people"]["member"], workspace=place["a"]
            ).update(role="viewer")
            return True
        return real(user_id, workspace, brief_id, held=True)

    monkeypatch.setattr(briefs_api, "can_edit_draft", then_viewer)
    assert send(mel, "put", f"/api/briefs/{brief.id}/done", {"done": True}).status_code == 403
    assert Draft.objects.get(brief=brief).done_at is None


def test_locking_the_members_of_a_workspace_deleted_meanwhile_is_404_not_a_crash(place):
    """`_lock_members` holds the workspace it was given: one deleted while the request
    waited is gone, and nothing is written for it."""
    from django.db import transaction

    stale = Workspace.objects.get(id=place["b"].id)
    named = {"workspace": str(place["b"].id), "name": "Workspace B"}
    send(place["owner"], "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    assert send(place["owner"], "post", "/api/workspace/delete", named).status_code == 204
    with pytest.raises(HttpError) as gone, transaction.atomic():
        people_api._lock_members(stale)
    assert gone.value.status_code == 404


def test_a_role_change_in_a_workspace_deleted_while_it_waited_is_404(place, monkeypatch):
    from .test_workspace_export_delete_edges import _in_thread

    owner = place["owner"]
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    bea = _person("bea@example.com", place["a"].organisation, b=(place["b"], "member"))
    real = people_api._lock_members
    deleting = _owner_again(place)
    send(deleting, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})

    def deleted_first(workspace):
        # The request has found its workspace; it is deleted on another connection before
        # the members are locked.
        named = {"workspace": str(place["b"].id), "name": "Workspace B"}
        thread, result = _in_thread(lambda: send(deleting, "post", "/api/workspace/delete", named))
        thread.join(timeout=30)
        assert result["value"].status_code == 204, result
        return real(workspace)

    monkeypatch.setattr(people_api, "_lock_members", deleted_first)
    changed = send(owner, "patch", f"/api/people/{bea.id}", {"role": "viewer"})
    assert changed.status_code == 404, changed.content
    assert not Workspace.objects.filter(id=place["b"].id).exists()


def test_a_role_change_waits_for_an_import_that_checked_the_role(place, monkeypatch):
    from .test_workspace_export_delete_edges import _in_thread, _waiting_on_a_lock

    brief = place["briefs"]["mine"]
    _ready(brief)
    mel = _login("mel@example.com")
    member = place["people"]["member"]
    real = briefs_api.jobs.enqueue_import
    change: dict = {}

    def demoted_meanwhile(*args, **kwargs):
        # Inside the import's transaction, after its role was checked: the demotion on
        # another connection waits until the import is queued.
        change["thread"], change["result"] = _in_thread(
            lambda: send(place["owner"], "patch", f"/api/people/{member.id}", {"role": "viewer"})
        )
        assert _waiting_on_a_lock(change["result"]), change["result"]
        return real(*args, **kwargs)

    monkeypatch.setattr(briefs_api.jobs, "enqueue_import", demoted_meanwhile)
    queued = send(mel, "post", f"/api/briefs/{brief.id}/draft/import", {"url": "https://example.com/page"})
    change["thread"].join(timeout=30)
    assert queued.status_code == 202, queued.content
    assert change["result"]["value"].status_code == 200, change["result"]
    assert access.role_in(member.pk, place["a"]) == "viewer"


def test_a_guest_upload_address_is_decided_under_the_role_it_was_checked_with(place, monkeypatch):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from .test_uploads import PNG
    from .test_workspace_export_delete_edges import _in_thread, _waiting_on_a_lock

    gus = _login("gus@example.com")
    guest = place["people"]["guest"]
    brief = place["briefs"]["mine"]
    _ready(brief)
    real = briefs_api._lock
    change: dict = {}

    def promoted_meanwhile(*args, **kwargs):
        # The guest's address is decided; making them a member on another connection waits
        # until the upload is stored, so it can't come back with an address they lack.
        change["thread"], change["result"] = _in_thread(
            lambda: send(place["owner"], "patch", f"/api/people/{guest.id}", {"role": "member"})
        )
        assert _waiting_on_a_lock(change["result"]), change["result"]
        return real(*args, **kwargs)

    monkeypatch.setattr(briefs_api, "_lock", promoted_meanwhile)
    image = SimpleUploadedFile("a.png", PNG, content_type="image/png")
    made = gus.post(
        f"/api/briefs/{brief.id}/uploads",
        {"file": image},
        headers={"X-CSRFToken": gus.cookies["csrftoken"].value},
    )
    change["thread"].join(timeout=30)
    assert made.status_code == 201, made.content
    assert made.json()["outside"] == f"/api/uploads/{made.json()['id']}"
    assert change["result"]["value"].status_code == 200, change["result"]


def test_an_admin_invite_accepted_while_a_sibling_workspace_is_deleted_takes_turns(place, monkeypatch):
    from .test_workspace_export_delete_edges import _in_thread, _waiting_on_a_lock

    owner, gus = place["owner"], place["people"]["guest"]
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    token = send(owner, "post", "/api/invites", {"email": "gus@example.com", "role": "admin"}).json()["token"]
    deleting = _owner_again(place)
    deletion: dict = {}
    real = people_api._promote

    def deleted_meanwhile(target, role):
        # Every workspace of the organization is held: deleting one waits for the accept.
        named = {"workspace": str(place["a"].id), "name": "My workspace"}
        deletion["thread"], deletion["result"] = _in_thread(
            lambda: send(deleting, "post", "/api/workspace/delete", named)
        )
        assert _waiting_on_a_lock(deletion["result"]), deletion["result"]
        return real(target, role)

    monkeypatch.setattr(people_api, "_promote", deleted_meanwhile)
    accepted = send(_login("gus@example.com"), "post", f"/api/access/invite/{token}", {})
    deletion["thread"].join(timeout=30)
    assert accepted.status_code == 200, accepted.content
    assert deletion["result"]["value"].status_code == 204, deletion["result"]
    assert access.role_in(gus.pk, place["b"]) == "admin"


def test_an_invite_being_made_and_one_being_accepted_for_the_same_email_take_turns(place, monkeypatch):
    from .test_workspace_export_delete_edges import _in_thread, _waiting_on_a_lock

    owner = place["owner"]
    first = send(owner, "post", "/api/invites", {"email": "vic2@example.com", "role": "viewer"}).json()[
        "token"
    ]
    real = people_api._not_in_already
    calls = []
    accept: dict = {}

    def accepted_meanwhile(workspace, email):
        calls.append(email)
        if len(calls) == 2:
            # Inside the new invite's transaction: the first link is accepted on another
            # connection now. It must wait for this one, not join in between.
            body = {"name": "Vic Two", "password": "a new passphrase!"}
            accept["thread"], accept["result"] = _in_thread(
                lambda: send(Client(enforce_csrf_checks=True), "post", f"/api/access/invite/{first}", body)
            )
            assert _waiting_on_a_lock(accept["result"]), accept["result"]
        real(workspace, email)

    monkeypatch.setattr(people_api, "_not_in_already", accepted_meanwhile)
    again = send(owner, "post", "/api/invites", {"email": "vic2@example.com", "role": "member"})
    accept["thread"].join(timeout=30)
    assert again.status_code == 201, again.content
    # The new link replaced the first, which the waiting accept then finds gone.
    assert accept["result"]["value"].status_code == 404, accept["result"]
    assert not User.objects.filter(email="vic2@example.com").exists()
    assert Invite.objects.get(email="vic2@example.com", revoked__isnull=True).role == "member"


def test_deleting_a_workspace_leaves_people_who_work_only_in_another_signed_in(place):
    b_only = _person("bea@example.com", place["a"].organisation, b=(place["b"], "member"))
    bea = _login("bea@example.com")
    send(bea, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    mel = _login("mel@example.com")
    gus = _login("gus@example.com")
    named = {"workspace": str(place["a"].id), "name": "My workspace"}
    assert send(place["owner"], "post", "/api/workspace/delete", named).status_code == 204
    assert bea.get("/api/session").json()["user"]["id"] == str(b_only.id)
    # Mel worked only in the deleted workspace: her sessions end.
    assert mel.get("/api/session").json()["user"] is None
    # Gus is also a guest in another organization, and the owner who deleted it has B.
    assert gus.get("/api/session").json()["workspace"]["id"] == str(place["elsewhere"].id)
    assert place["owner"].get("/api/session").json()["workspace"]["id"] == str(place["b"].id)


def test_an_invite_ends_when_its_maker_can_no_longer_make_it(place):
    ada = _login("ada@example.com")
    made = send(ada, "post", "/api/invites", {"email": "friend@example.com", "role": "admin"})
    assert made.status_code == 201, made.content
    token = made.json()["token"]
    # Ada is made a member of this workspace: she can't invite any more.
    admin = place["people"]["admin"]
    assert send(place["owner"], "patch", f"/api/people/{admin.id}", {"role": "member"}).status_code == 200
    assert Client().get(f"/api/access/invite/{token}").status_code == 404
    body = {"name": "Friend", "password": "a new passphrase!"}
    assert (
        send(Client(enforce_csrf_checks=True), "post", f"/api/access/invite/{token}", body).status_code == 404
    )
    assert not User.objects.filter(email="friend@example.com").exists()


def test_removing_someone_ends_the_invites_they_made(place):
    ada = _login("ada@example.com")
    send(ada, "post", "/api/invites", {"email": "friend@example.com", "role": "member"})
    admin = place["people"]["admin"]
    assert send(place["owner"], "delete", f"/api/people/{admin.id}").status_code == 204
    assert Invite.objects.get(email="friend@example.com").revoked is not None


def test_access_rows_from_before_a_promotion_do_not_come_back_after_a_demotion(place):
    owner = place["owner"]
    pia = _person("pia@example.com", place["a"].organisation, b=(place["b"], "member"))
    # Made admin from B, where she is a member, then viewer from A.
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    assert send(owner, "patch", f"/api/people/{pia.id}", {"role": "admin"}).status_code == 200
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["a"].id)})
    assert send(owner, "patch", f"/api/people/{pia.id}", {"role": "viewer"}).status_code == 200
    assert access.role_in(pia.pk, place["a"]) == "viewer"
    assert access.role_in(pia.pk, place["b"]) is None


def test_a_guest_made_member_and_guest_again_gets_back_no_briefs(place):
    owner, gus = place["owner"], place["people"]["guest"]
    assert send(owner, "patch", f"/api/people/{gus.id}", {"role": "member"}).status_code == 200
    assert send(owner, "patch", f"/api/people/{gus.id}", {"role": "guest"}).status_code == 200
    assert not BriefAssignment.objects.filter(workspace=place["a"], membership__user=gus).exists()
    assert _login("gus@example.com").get("/api/briefs").json()["items"] == []


def test_only_those_who_can_change_a_brief_get_its_lasting_image_addresses(place):
    briefs = place["briefs"]
    Upload.objects.create(
        workspace=place["a"], brief=briefs["mine"], name="a.png", kind="image/png", size=1, data=b"x", key="k"
    )
    member = _login("mel@example.com").get(f"/api/briefs/{briefs['mine'].id}").json()
    viewer = _login("vic@example.com").get(f"/api/briefs/{briefs['mine'].id}").json()
    guest = _login("gus@example.com").get(f"/api/briefs/{briefs['mine'].id}").json()
    assert len(member["images"]) == 1
    assert viewer["images"] == {} and guest["images"] == {}


@pytest.mark.no_lock_order_check
@pytest.mark.parametrize(
    ("order", "in_order"),
    [
        ("ORDER BY id", True),
        ("ORDER BY 1", True),
        ("ORDER BY accounts_user.id", True),
        ('ORDER BY "accounts_user"."id"', True),
        ("ORDER BY id DESC", False),
        ("ORDER BY 1 DESC", False),
        ("ORDER BY email", False),
        ("", False),
    ],
)
def test_the_lock_guard_knows_accounts_locked_in_id_order_however_it_is_written(place, order, in_order):
    from django.db import connection, transaction

    from .sqlguard import LockOrder, watching

    ids = [place["people"]["owner"].pk, place["people"]["member"].pk]
    checker = LockOrder()
    with watching(checker), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f"SELECT id FROM accounts_user WHERE id IN (%s, %s) {order} FOR UPDATE", ids)
    assert (not checker.problems) == in_order, checker.problems


@pytest.mark.no_lock_order_check
def test_the_lock_guard_reads_djangos_own_order_by_1(place):
    from django.db import transaction

    from .sqlguard import LockOrder, watching

    ids = [place["people"]["owner"].pk, place["people"]["member"].pk]
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        list(User.objects.select_for_update().filter(id__in=ids).order_by("id").values_list("id", flat=True))
    assert not checker.problems, checker.problems


@pytest.mark.no_lock_order_check
def test_the_lock_guard_takes_order_by_1_as_id_order_only_when_the_id_is_selected_first(place):
    from django.db import connection, transaction

    from .sqlguard import LockOrder, watching

    ids = [place["people"]["owner"].pk, place["people"]["member"].pk]
    checker = LockOrder()
    with watching(checker), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT email, id FROM accounts_user WHERE id IN (%s, %s) ORDER BY 1 FOR UPDATE", ids)
    assert checker.problems


@pytest.mark.no_lock_order_check
@pytest.mark.parametrize(
    "sql",
    [
        # Only the inner query is in order; the accounts are locked in falling order.
        "SELECT id FROM accounts_user WHERE id IN"
        " (SELECT id FROM accounts_user WHERE id IN (%s, %s) ORDER BY id) ORDER BY id DESC FOR UPDATE",
        # The first column is the membership's id, not the account's.
        'SELECT "accounts_membership"."id", "accounts_user"."id" FROM "accounts_user" INNER JOIN'
        ' "accounts_membership" ON ("accounts_membership"."user_id" = "accounts_user"."id")'
        ' WHERE "accounts_user"."id" IN (%s, %s) ORDER BY 1 FOR UPDATE OF "accounts_user"',
        # The join starts from the memberships, but OF locks the accounts, in falling order.
        'SELECT "accounts_membership"."id" FROM "accounts_membership" INNER JOIN "accounts_user"'
        ' ON ("accounts_membership"."user_id" = "accounts_user"."id")'
        ' WHERE "accounts_user"."id" IN (%s, %s) ORDER BY "accounts_user"."id" DESC'
        ' FOR UPDATE OF "accounts_user"',
        # Two tables locked in one statement.
        'SELECT "accounts_user"."id" FROM "accounts_user" INNER JOIN "accounts_membership"'
        ' ON ("accounts_membership"."user_id" = "accounts_user"."id")'
        ' WHERE "accounts_user"."id" IN (%s, %s) ORDER BY "accounts_user"."id"'
        ' FOR UPDATE OF "accounts_user", "accounts_membership"',
        # Two tables locked in two clauses.
        'SELECT "accounts_user"."id" FROM "accounts_user" INNER JOIN "accounts_membership"'
        ' ON ("accounts_membership"."user_id" = "accounts_user"."id")'
        ' WHERE "accounts_user"."id" IN (%s, %s) ORDER BY "accounts_user"."id"'
        ' FOR UPDATE OF "accounts_user" FOR SHARE OF "accounts_membership"',
        # An id with no table named, in a join, could be either table's.
        'SELECT "accounts_user"."id" FROM "accounts_user" INNER JOIN "accounts_membership"'
        ' ON ("accounts_membership"."user_id" = "accounts_user"."id")'
        ' WHERE "accounts_user"."id" IN (%s, %s) ORDER BY id FOR UPDATE OF "accounts_user"',
    ],
)
def test_the_lock_guard_goes_by_the_outer_order_and_the_locked_table(place, sql):
    from django.db import connection, transaction

    from .sqlguard import LockOrder, watching

    ids = [place["people"]["owner"].pk, place["people"]["member"].pk]
    checker = LockOrder()
    with watching(checker), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(sql, ids)
    assert checker.problems


def test_accepting_an_admin_invite_clears_rows_a_later_demotion_would_bring_back(place):
    owner, gus = place["owner"], place["people"]["guest"]
    send(owner, "post", "/api/session/workspace", {"workspace": str(place["b"].id)})
    token = send(owner, "post", "/api/invites", {"email": "gus@example.com", "role": "admin"}).json()["token"]
    signed_in = _login("gus@example.com")
    assert send(signed_in, "post", f"/api/access/invite/{token}", {}).status_code == 200
    membership = Membership.objects.get(user=gus, organisation=place["a"].organisation)
    assert membership.role == "admin"
    assert not WorkspaceAccess.objects.filter(membership=membership).exists()
    assert not BriefAssignment.objects.filter(membership=membership).exists()
    # Made a viewer of B later: nothing of A comes back.
    assert send(owner, "patch", f"/api/people/{gus.id}", {"role": "viewer"}).status_code == 200
    assert access.role_in(gus.pk, place["a"]) is None
    # Their guest place in the other organization is not this organization's to clear.
    assert access.role_in(gus.pk, place["elsewhere"]) == "guest"


def test_a_demotion_revokes_the_invites_the_new_role_cannot_make(place):
    owner, admin = place["owner"], place["people"]["admin"]
    ada = _login("ada@example.com")
    token = send(ada, "post", "/api/invites", {"email": "friend@example.com", "role": "member"}).json()[
        "token"
    ]
    assert send(owner, "patch", f"/api/people/{admin.id}", {"role": "member"}).status_code == 200
    assert Invite.objects.get(email="friend@example.com").revoked is not None
    # Made admin again: the link stays dead.
    assert send(owner, "patch", f"/api/people/{admin.id}", {"role": "admin"}).status_code == 200
    assert Client().get(f"/api/access/invite/{token}").status_code == 404


def test_an_owner_made_admin_loses_only_their_owner_invites(place):
    owner = place["owner"]
    otto = _person("otto@example.com", place["a"].organisation, "owner")
    signed_in = _login("otto@example.com")
    send(signed_in, "post", "/api/invites", {"email": "boss@example.com", "role": "owner"})
    send(signed_in, "post", "/api/invites", {"email": "staff@example.com", "role": "member"})
    assert send(owner, "patch", f"/api/people/{otto.id}", {"role": "admin"}).status_code == 200
    assert Invite.objects.get(email="boss@example.com").revoked is not None
    assert Invite.objects.get(email="staff@example.com").revoked is None


def test_a_guest_upload_is_handed_back_at_its_in_app_address(place):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from .test_uploads import PNG

    gus = _login("gus@example.com")
    brief = place["briefs"]["mine"]
    _ready(brief)
    image = SimpleUploadedFile("a.png", PNG, content_type="image/png")
    made = gus.post(
        f"/api/briefs/{brief.id}/uploads",
        {"file": image},
        headers={"X-CSRFToken": gus.cookies["csrftoken"].value},
    )
    assert made.status_code == 201, made.content
    assert made.json()["outside"] == made.json()["url"] == f"/api/uploads/{made.json()['id']}"


def test_an_import_refused_once_the_role_is_lowered_while_it_waited(place, monkeypatch):
    from briefs import api as briefs_api

    brief = place["briefs"]["mine"]
    _ready(brief)
    mel = _login("mel@example.com")
    real = briefs_api.budget.guard

    def demoted_meanwhile(*args, **kwargs):
        real(*args, **kwargs)
        WorkspaceAccess.objects.filter(
            membership__user__email="mel@example.com", workspace=place["a"]
        ).update(role="viewer")

    monkeypatch.setattr(briefs_api.budget, "guard", demoted_meanwhile)
    refused = send(mel, "post", f"/api/briefs/{brief.id}/draft/import", {"url": "https://example.com/page"})
    assert refused.status_code == 403, refused.content
    assert not Job.objects.filter(kind="import_page").exists()


@pytest.mark.parametrize("who", ["admin", "viewer", "guest"])
def test_restoring_someone_gives_back_the_role_they_had(place, who):
    owner, person = place["owner"], place["people"][who]
    # Mixed: a viewer here is a member of B too.
    if who == "viewer":
        membership = Membership.objects.get(user=person, organisation=place["a"].organisation)
        WorkspaceAccess.objects.create(workspace=place["b"], membership=membership, role="member")
    assert send(owner, "delete", f"/api/people/{person.id}").status_code == 204
    restored = send(owner, "post", f"/api/people/{person.id}/restore")
    assert restored.status_code == 200, restored.content
    assert restored.json()["role"] == who
    assert access.role_in(person.pk, place["a"]) == who
    if who == "admin":
        assert access.role_in(person.pk, place["b"]) == "admin"
    if who == "viewer":
        assert access.role_in(person.pk, place["b"]) == "member"
    if who == "guest":
        # Given back the brief they had, and no other.
        assert access.can(person.pk, access.Action.WRITE, place["a"], place["briefs"]["mine"].id)
        assert not access.can(person.pk, access.Action.READ, place["a"], place["briefs"]["theirs"].id)


def test_restoring_an_owner_gives_back_owner(place):
    owner = place["owner"]
    otto = _person("otto@example.com", place["a"].organisation, "owner")
    assert send(owner, "delete", f"/api/people/{otto.id}").status_code == 204
    restored = send(owner, "post", f"/api/people/{otto.id}/restore")
    assert restored.status_code == 200, restored.content
    assert restored.json()["role"] == "owner"
    assert access.role_in(otto.pk, place["b"]) == "owner"
