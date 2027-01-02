"""Exporting and deleting a workspace (docs/decisions/0040).

Built from the list of models, so a model added later that holds workspace data
fails here until the export and delete have been decided for it.
"""

import io
import json
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.db import models, transaction
from django.test import Client
from django.utils import timezone

from accounts.models import (
    BriefAssignment,
    Invite,
    Membership,
    Organisation,
    ResetLink,
    User,
    Workspace,
    WorkspaceAccess,
    new_link_token,
)
from alerts.models import Alert, Destination, OwnAlert, SiteCheck, Told
from analytics.models import (
    AnalyticsGap,
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    AnalyticsSource,
    HostDay,
    KeyEventDay,
    LandingChannelDay,
    LandingCountryDay,
    LandingDay,
    LandingDeviceDay,
    LandingSourceDay,
    NotFoundDay,
    NotFoundTitles,
    PageViewDay,
    SiteAnalytics,
    TotalDay,
)
from bing import models as bing
from briefs import jobs
from briefs.models import (
    Brief,
    BriefTag,
    Draft,
    DraftVersion,
    Folder,
    Job,
    LinkTargets,
    Schedule,
    ShareLink,
    Tag,
    Upload,
)
from changes.models import Move, Note, NotePage, PageVersion, SeoTest, SeoTestPage
from crawlers.models import (
    CrawledAddress,
    CrawlerDay,
    CrawlerLog,
    CrawlerPageDay,
    CrawlerRequest,
    LogBatch,
    LogDay,
    LogUpload,
)
from filters.models import BrandWords, KeptFilter, SavedFilter, SiteGroup
from googledata import connections
from googledata.models import (
    AppearanceDay,
    AppearanceQueryDay,
    AppearanceSplitDay,
    AppearanceTotal,
    BrandDay,
    BrandPageDay,
    BrandQueryDay,
    ConnectAttempt,
    HourPage,
    HourTotal,
    OrganisationConnection,
    OwnQueryDay,
    OwnQueryDeviceDay,
    OwnQuerySplitDay,
    PageDay,
    PageDeviceDay,
    Property,
    PropertyDay,
    PropertyTotal,
    ProvisionalDay,
    ProvisionalPage,
    QueryDay,
    QueryDeviceDay,
    QuerySplitDay,
    SearchAddress,
    SearchDay,
    SearchGap,
    SearchPart,
    SearchQuery,
    SiteProperty,
    SourcePageDay,
    SourceQueryDay,
    WorkspaceConnection,
)
from googleindex.models import (
    IndexChange,
    IndexDay,
    PageIndex,
    Sitemap,
    SitemapCheck,
    SitemapPage,
    SiteShare,
)
from portfolio.models import (
    CountedDay,
    GroupedSite,
    OverviewLayout,
    SiteChoice,
    SiteCount,
    SiteMove,
)
from portfolio.models import SiteGroup as GroupOfSites
from publicapi.models import ApiToken, Webhook, WebhookDelivery
from publishing.models import Publication, PublishAttempt, PublishConnection, PublishedMedia
from reports.models import FollowedSearch, SavedReport, SearchCount
from sharing.models import Brand, LinkEmail, SiteLink, SiteReport
from sites.models import (
    DismissedIdea,
    DismissedPage,
    KeywordBrief,
    LinkCheck,
    Page,
    PageKeyword,
    PageLink,
    PageScore,
    PageUrl,
    Site,
    SiteMarket,
    SitePage,
    SiteScope,
    SiteSource,
)
from usage.models import Budget, CostRecord
from webvitals.models import PageVitals, SiteVitals, VitalsCheck
from workspaces import exports
from workspaces.archive import IN_ARCHIVE, LEFT_OUT
from workspaces.delete import delete_workspace, lock
from workspaces.models import ExportPart, WorkspaceExport
from workspaces.tenancy import tenant_models, workspace_field

from .helpers import OWNER, member_of, send

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "a long enough passphrase"
PNG = b"\x89PNG\r\n\x1a\n" + b"fake image bytes "


def _sign_in(email: str) -> Client:
    client = Client(enforce_csrf_checks=True)
    res = send(client, "post", "/api/login", {"email": email, "password": PASSWORD})
    assert res.status_code == 200, res.content
    return client


def _person(workspace: Workspace, email: str, role: str = "member") -> User:
    user = User.objects.filter(email=email).first() or User.objects.create_user(email, PASSWORD, name=email)
    member_of(user=user, organisation=workspace.organisation, role=role)
    return user


# Shorter than a generated token: an install's key is still a secret.
SEARCH_KEY = "fc-key-sentinel"


def _fill_bing(workspace: Workspace, site: Site, tag: str, when: datetime) -> list[str]:
    """A row of everything Bing gives (decision 0180), and the key's secrets."""
    key = bing.BingKey(workspace=workspace, name=f"{tag} bing", added=when)
    key.key_sealed = f"{tag}-bing-key-sealed"
    key.save()
    held = bing.BingSite.objects.create(workspace=workspace, key=key, url=f"https://{tag}.example/bing/")
    bing.BingLink.objects.create(workspace=workspace, site=site, bing_site=held)
    of = {"workspace": workspace, "bing_site": held}
    figure = {**of, "day": when.date(), "clicks": 1, "impressions": 2}
    at = {"digest": f"{tag}-d", "address": f"https://{tag}.example/bing/a", "key": f"{tag}.example/bing/a"}
    query = bing.BingQuery.objects.create(**of, digest=f"{tag}-q", query=f"{tag} bing search")
    page = bing.BingPage.objects.create(**of, **at, host=f"{tag}.example", path="/bing/a")
    linked = bing.LinkedPage.objects.create(
        **of, **at, host=f"{tag}.example", path="/bing/a", count=1, listed=when
    )
    bing.Answer.objects.create(**of, method="GetFeeds", asked=when)
    bing.Skipped.objects.create(**of, method="GetUrlLinks", digest=f"{tag}-s", what=tag, asked=when)
    bing.TotalDay.objects.create(**figure)
    bing.QueryStat.objects.create(**figure, query=query)
    bing.PageStat.objects.create(**figure, page=page)
    bing.PageQueryStat.objects.create(**figure, page=page, query=query)
    bing.QueryTrafficDay.objects.create(**figure, query=query)
    bing.CrawlDay.objects.create(**of, day=when.date())
    seen = {"first_seen": when, "last_seen": when}
    bing.CrawlIssue.objects.create(**of, **at, **seen, host=f"{tag}.example", path="/bing/a", http_code=404)
    bing.InboundLink.objects.create(
        **of, **seen, page=linked, digest=f"{tag}-l", source=f"https://{tag}.org/"
    )
    bing.Sitemap.objects.create(
        **of, digest=f"{tag}-m", url=f"https://{tag}.example/bing/sitemap.xml", listed=when
    )
    return [key.key_sealed]


def _fill(workspace: Workspace, author: User, tag: str) -> dict:
    """At least one row of every kind of workspace data, and the secrets that go with them."""
    brief = Brief.objects.create(
        workspace=workspace,
        keyword=f"{tag} keyword",
        country="AU",
        status=Brief.Status.READY,
        data={
            "terms": [{"term": f"{tag} term"}],
            "weights": {"coverage": 0.65, "usage": 0.1, "structure": 0.25},
        },
        writer_brief={
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": f"{tag} instructions"}]}],
        },
        created_by=author,
    )
    folder = Folder.objects.create(workspace=workspace, name=f"{tag} client")
    label = Tag.objects.create(workspace=workspace, name=f"{tag} campaign")
    Brief.objects.filter(id=brief.id).update(folder=folder)
    BriefTag.objects.create(workspace=workspace, brief=brief, tag=label)
    site = Site.objects.create(
        workspace=workspace, name=f"{tag} site", home=f"https://{tag}.example.com/", is_default=True
    )
    SiteScope.objects.create(workspace=workspace, site=site, host=f"{tag}.example.com", path="/")
    SiteMarket.objects.create(workspace=workspace, site=site, country="AU", language="en", is_primary=True)
    SiteSource.objects.create(
        workspace=workspace, site=site, kind="sitemap", value=f"https://{tag}.example.com/sitemap.xml"
    )
    when = timezone.now()
    page = Page.objects.create(
        workspace=workspace, address=f"https://{tag}.example.com/a", first_seen=when, last_seen=when
    )
    PageUrl.objects.create(
        workspace=workspace, page=page, key=f"{tag}.example.com/a", host=f"{tag}.example.com", path="/a"
    )
    SitePage.objects.create(workspace=workspace, site=site, page=page)
    PageKeyword.objects.create(workspace=workspace, site=site, page=page, keyword=f"{tag} keyword")
    DismissedPage.objects.create(workspace=workspace, site=site, page=page)
    note = Note.objects.create(
        workspace=workspace,
        site=site,
        about="pages",
        start="2026-12-01",
        end="2026-12-02",
        text=f"{tag} note",
    )
    NotePage.objects.create(workspace=workspace, note=note, key=f"{tag}.example.com/", address=page.address)
    PageVersion.objects.create(
        workspace=workspace, page=page, site=site, found=when, seen=when, title=f"{tag} title"
    )
    Move.objects.create(
        workspace=workspace,
        old=f"https://{tag}.example.com/old",
        old_key=f"{tag}.example.com/old",
        new=page.address,
        new_key=f"{tag}.example.com/",
        was=page,
        how="person",
    )
    test = SeoTest.objects.create(
        workspace=workspace, site=site, name=f"{tag} test", changed="2026-12-01", weeks=2
    )
    SeoTestPage.objects.create(
        workspace=workspace, test=test, key=f"{tag}.example.com/", address=page.address
    )
    DismissedIdea.objects.create(workspace=workspace, site=site, keyword=f"{tag} idea")
    shared = SiteLink(workspace=workspace, site=site, name=f"{tag} client", shows={"screens": ["chart"]})
    shared.lock_with(f"{tag} password")
    shared.save()
    written = SiteReport.objects.create(
        workspace=workspace, site=site, title=f"{tag} report", about={}, sections=[{"kind": "totals"}]
    )
    sent = SiteLink.objects.create(workspace=workspace, site=site, report=written)
    LinkEmail.objects.create(
        workspace=workspace, link=sent, to=["kim@example.com"], every="week", day=1, next_on=date(2027, 1, 4)
    )
    Brand.objects.create(workspace=workspace, name=f"{tag} agency", accent="#0a66c2")
    SearchCount.objects.create(
        workspace=workspace,
        site=site,
        start="2026-06-01",
        end="2026-06-28",
        mark="made-up",
        counts=[1, 2, 3, 4],
    )
    SavedReport.objects.create(
        workspace=workspace, site=site, report="close-to-the-top", name=f"{tag} report", settings={"goal": 3}
    )
    FollowedSearch.objects.create(
        workspace=workspace, site=site, page=page, search=f"{tag} rank", followed=True
    )
    said = [{"on": "query", "operator": "contains", "value": tag}]
    own = {"workspace": workspace, "site": site, "conditions": said}
    SavedFilter.objects.create(**own, name=f"{tag} filter", made_by=author, shared=True)
    KeptFilter.objects.create(**own, digest=tag)
    BrandWords.objects.create(workspace=workspace, site=site, words=[tag])
    SiteGroup.objects.create(workspace=workspace, site=site, kind="page", name=f"{tag} group", rules=said)
    PageScore.objects.create(
        workspace=workspace, site=site, page=page, keyword=f"{tag} keyword", score=61, tried=timezone.now()
    )
    KeywordBrief.objects.create(
        workspace=workspace, keyword=f"{tag} keyword", country="AU", language="en", data={"keyword": tag}
    )
    PageLink.objects.create(
        workspace=workspace, page=page, position=0, address="https://example.com/b", key="example.com/b"
    )
    LinkCheck.objects.create(workspace=workspace, address="https://example.com/b", checked_at=timezone.now())
    SiteCheck.objects.create(workspace=workspace, site=site, check_name="search.fell", on=True)
    OwnAlert.objects.create(workspace=workspace, site=site, name=f"{tag} own", rule={"metric": "clicks"})
    Alert.objects.create(
        workspace=workspace,
        site=site,
        check_name="search.fell",
        severity="look",
        title=f"{tag} clicks fell",
        items=[{"kind": "search", "name": f"{tag} searched for"}],
        updated=when,
        changed=when,
        changed_by=author,
    )
    Brief.objects.filter(id=brief.id).update(site=site, page=page)
    # A guest given this brief (decision 0051).
    guest = User.objects.create_user(f"{tag}-guest@example.com", PASSWORD, name=f"{tag} guest")
    seat = Membership.objects.create(
        user=guest, organisation=workspace.organisation, role=Membership.Role.MEMBER
    )
    WorkspaceAccess.objects.create(workspace=workspace, membership=seat, role=WorkspaceAccess.Role.GUEST)
    BriefAssignment.objects.create(workspace=workspace, brief=brief, membership=seat)
    upload = Upload.objects.create(
        workspace=workspace,
        brief=brief,
        name=f"{tag}.png",
        kind="image/png",
        size=len(PNG) + len(tag),
        data=PNG + tag.encode(),
        created_by=author,
    )
    Draft.objects.create(
        workspace=workspace,
        brief=brief,
        seo_title=f"{tag} title",
        description=f"{tag} description",
        social_title=f"{tag} shared",
        social_mode="chosen",
        social_upload=upload,
        links_skipped=[f"https://example.com/{tag}"],
        doc={
            "type": "doc",
            "content": [
                {
                    "type": "heading",
                    "attrs": {"level": 1},
                    "content": [{"type": "text", "text": f"{tag} heading"}],
                },
                {
                    "type": "paragraph",
                    "content": [{"type": "text", "text": f"{tag} paragraph", "marks": [{"type": "bold"}]}],
                },
                {"type": "image", "attrs": {"src": f"/api/uploads/{upload.id}", "alt": f"{tag} alt"}},
            ],
        },
    )
    DraftVersion.objects.create(
        workspace=workspace,
        brief=brief,
        created=timezone.now(),
        revision=1,
        last_revision=1,
        labels=[{"what": "done", "by": f"{tag} editor", "link": False, "at": "2026-01-01"}],
        fingerprint=tag,
        size=2,
        doc={
            "type": "doc",
            "content": [{"type": "paragraph", "content": [{"type": "text", "text": f"{tag} earlier"}]}],
        },
        featured_mode="first",
        social_mode="featured",
        saved_by_name=f"{tag} author",
    )
    LinkTargets.objects.create(workspace=workspace, brief=brief, made_from=tag, targets=[{"title": tag}])
    link = ShareLink.objects.create(workspace=workspace, brief=brief, label=f"{tag} link", created_by=author)
    app_password = f"{tag[:4]} abcd EFGH 1234 ijkl MNOP"
    connection_row = PublishConnection.objects.create(
        workspace=workspace,
        site=site,
        name=f"{tag} live",
        rest_root=f"https://{tag}.example.com/wp-json/",
        login=f"{tag}-editor",
        password=app_password,
        connected_by=author,
    )
    publication = Publication.objects.create(
        workspace=workspace, brief=brief, connection=connection_row, page=page
    )
    PublishAttempt.objects.create(
        workspace=workspace,
        publication=publication,
        connection=connection_row,
        user=author,
        action=PublishAttempt.Action.CREATE,
        status="draft",
        sent={"title": f"{tag} sent title", "content": f"<p>{tag} sent content</p>"},
    )
    PublishedMedia.objects.create(
        workspace=workspace,
        upload=upload,
        connection=connection_row,
        media_id=7,
        address=f"https://{tag}.example.com/a.png",
        bytes_hash="0" * 64,
    )
    # Not due for a day, so the worker in these tests never picks it up. `run_after` is
    # set on insert whatever is passed, so it is pushed back after.
    job = Job.objects.create(workspace=workspace, kind="build_brief", payload={"brief_id": str(brief.id)})
    Job.objects.filter(id=job.id).update(run_after=timezone.now() + timedelta(days=1))
    invite_token, invite_hash = new_link_token()
    Invite.objects.create(
        workspace=workspace,
        email=f"invited-{tag}@example.com",
        token_hash=invite_hash,
        created_by=author,
        expires=timezone.now() + timedelta(days=7),
    )
    reset_token, reset_hash = new_link_token()
    ResetLink.objects.create(
        workspace=workspace,
        user=author,
        token_hash=reset_hash,
        created_by=author,
        expires=timezone.now() + timedelta(hours=1),
    )
    token_row, api_secret = ApiToken.issue(workspace, f"{tag} token", author)
    # People paste links and keys into what they write. None of them may leave in an export.
    pasted = (
        f"Share https://app.example.com/s/{link.token} invite https://app.example.com/invite/{invite_token}"
        f" key {api_secret}"
    )
    Brief.objects.filter(id=brief.id).update(
        writer_brief={
            "type": "doc",
            "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": f"{tag} instructions"}]},
                {"type": "paragraph", "content": [{"type": "text", "text": pasted}]},
            ],
        }
    )
    Draft.objects.filter(brief=brief).update(
        doc={
            "type": "doc",
            "content": [
                *Draft.objects.get(brief=brief).doc["content"],
                {
                    "type": "paragraph",
                    "content": [
                        {
                            "type": "text",
                            "text": "the shared draft",
                            "marks": [{"type": "link", "attrs": {"href": f"/s/{link.token}"}}],
                        },
                        {"type": "text", "text": f" or {link.token} on its own"},
                        # After a line break, which JSON writes as `\\n` right before the key.
                        {"type": "text", "text": f" and a key on its own line:\n{api_secret}"},
                        # Straight after an underscore, with no word boundary before it.
                        {"type": "text", "text": f" glued_{api_secret}"},
                        # The install's search key, which is shorter than any token.
                        {"type": "text", "text": f" and the search key {SEARCH_KEY}"},
                        {"type": "text", "text": f" and the website's password {app_password}"},
                    ],
                },
            ],
        }
    )
    # A token as a title becomes part of a file name inside the archive.
    Brief.objects.filter(id=brief.id).update(title=link.token.lower())
    webhook = Webhook.objects.create(
        workspace=workspace,
        url=f"https://{tag}.example.com/hook",
        events=["brief.ready"],
        secret=Webhook.new_secret(),
        created_by=author,
    )
    WebhookDelivery.objects.create(
        workspace=workspace,
        webhook=webhook,
        event="brief.ready",
        brief_id=brief.id,
        payload={"id": str(brief.id)},
    )
    slack = Destination(workspace=workspace, site=site, kind="slack", name=f"{tag} channel", by=author)
    slack.seal(f"https://hooks.slack.com/services/T0/B0/{tag}secret")
    slack.save()
    Destination.objects.create(workspace=workspace, kind="webhook", webhook=webhook, by=author)
    for alert in Alert.objects.filter(workspace=workspace):
        Told.objects.create(workspace=workspace, destination=slack, alert=alert, news="new")
    old = WorkspaceExport.objects.create(
        workspace=workspace, requested_by=author, status=WorkspaceExport.Status.FAILED
    )
    ExportPart.objects.create(workspace=workspace, export=old, number=0, data=b"old part")
    CostRecord.objects.create(
        workspace=workspace,
        kind="search",
        provider="dataforseo",
        usd=Decimal("0.004"),
        what=f"serp: {tag} keyword (AU)",
        brief_id=brief.id,
        brief_keyword=f"{tag} keyword",
        user_id=author.id,
        job_kind="build_brief",
    )
    Budget.objects.create(workspace=workspace, usd=Decimal("25.00"))
    google = [f"1//{tag}-org-google-token", f"1//{tag}-own-google-token"]
    for row, token in (
        (OrganisationConnection(organisation=workspace.organisation), google[0]),
        (WorkspaceConnection(workspace=workspace), google[1]),
    ):
        row.token_sealed = connections._seal(row.id, token)
        row.connected, row.connected_by = when, author
        row.save()
        google.append(row.token_sealed)
    ConnectAttempt.objects.create(
        workspace=workspace,
        user=author,
        state_hash=f"{tag}-state",
        session_hash=f"{tag}-session",
        verifier=f"{tag}-google-verifier",
        redirect_uri="https://briefs.example.com/api/google/callback",
        level="workspace",
        started=when,
    )
    google.append(f"{tag}-google-verifier")
    prop = Property.objects.create(
        workspace=workspace, site_url=f"https://{tag}.example/", level="workspace", status="done"
    )
    SiteProperty.objects.create(workspace=workspace, site=site, property=prop)
    of_property = {"workspace": workspace, "property": prop}
    SearchDay.objects.create(**of_property, day=when.date(), imported=when)
    SiteCount.objects.create(workspace=workspace, site=site, shape=f"{tag}-shape", counted=when)
    CountedDay.objects.create(workspace=workspace, site=site, property=prop, day=when.date(), clicks=3)
    SiteChoice.objects.create(workspace=workspace, site=site, user=author, pinned=True)
    OverviewLayout.objects.create(
        workspace=workspace, user=author, boxes=[{"name": "queries", "shown": True}]
    )
    SiteMove.objects.create(workspace=workspace, old=site, new=site, moved_on=when.date())
    group = GroupOfSites.objects.create(workspace=workspace, name=f"{tag} sites", owner=author)
    GroupedSite.objects.create(workspace=workspace, group=group, site=site)
    address = SearchAddress.objects.create(
        **of_property, digest=f"{tag}-address", address=f"https://{tag}.example/searched"
    )
    query = SearchQuery.objects.create(**of_property, digest=f"{tag}-query", query=f"{tag} searched for")
    figures = {
        **of_property,
        "address": address,
        "day": when.date(),
        "country": "aus",
        "clicks": 3,
        "impressions": 40,
        "position": 4.5,
    }
    PageDay.objects.create(**figures)
    QueryDay.objects.create(**figures, query=query)
    SearchPart.objects.create(
        **of_property, source="discover", kind="page", day=when.date(), imported=when, capped=True
    )
    SearchGap.objects.create(**of_property, source="news", kind="query", why="refused")
    stood = {"workspace": workspace, "page": page, "verdict": "PASS", "indexed": True}
    PageIndex.objects.create(
        **stood,
        address=page.address,
        tried=when,
        checked=when,
        answer={"inspectionResultLink": f"{tag}-link"},
    )
    IndexChange.objects.create(**stood, seen=when)
    IndexDay.objects.create(workspace=workspace, site=site, day=when.date(), pages=1, checked=1, indexed=1)
    sitemap = Sitemap.objects.create(
        workspace=workspace,
        site=site,
        site_url=prop.site_url,
        address=f"https://{tag}.example/sitemap.xml",
        key=f"{tag}-sitemap",
    )
    SitemapPage.objects.create(workspace=workspace, sitemap=sitemap, page=page)
    SitemapCheck.objects.create(workspace=workspace, site=site, tried=when)
    vitals = {"workspace": workspace, "form": "phone", "tried": when, "checked": when, "lcp": 2400}
    PageVitals.objects.create(**vitals, page=page, address=page.address)
    SiteVitals.objects.create(**vitals, site=site, address=f"https://{tag}.example")
    VitalsCheck.objects.create(workspace=workspace, site=site, tried=when)
    SiteShare.objects.create(
        workspace=workspace, site=site, site_url=prop.site_url, key=f"{tag}-key", day=when.date()
    )
    Schedule.objects.create(
        workspace=workspace, kind="check_search_console", subject=of_property["property"].id, due=when
    )
    # As Discover gives them: no position, so null in the archive too.
    split = {
        **of_property,
        "day": when.date(),
        "source": "discover",
        "clicks": 2,
        "impressions": 30,
        "position": None,
    }
    PropertyTotal.objects.create(**split)
    PropertyDay.objects.create(**split, country="aus", device="mobile")
    OwnQueryDay.objects.create(**split, query=query, country="aus")
    OwnQueryDeviceDay.objects.create(**split, query=query, device="mobile")
    SourcePageDay.objects.create(**split, address=address)
    PageDeviceDay.objects.create(**split, address=address, country="aus", device="mobile")
    SourceQueryDay.objects.create(**split, address=address, query=query, country="aus")
    QueryDeviceDay.objects.create(**split, address=address, query=query, device="mobile")
    early = {**split, "source": "web", "read": when}
    ProvisionalDay.objects.create(**early, changing=True)
    ProvisionalPage.objects.create(**early, address=address)
    AppearanceDay.objects.create(**split, address=address, appearance="VIDEO")
    whole = {**split, "country": "aus", "device": "mobile"}
    QuerySplitDay.objects.create(**whole, address=address, query=query)
    OwnQuerySplitDay.objects.create(**whole, query=query)
    AppearanceTotal.objects.create(**split, appearance="VIDEO")
    AppearanceSplitDay.objects.create(**whole, address=address, appearance="VIDEO")
    AppearanceQueryDay.objects.create(**whole, address=address, query=query, appearance="VIDEO")
    BrandDay.objects.create(**whole, brand="branded")
    BrandPageDay.objects.create(**whole, address=address, brand="branded")
    BrandQueryDay.objects.create(**split, query=query, brand="branded")
    HourTotal.objects.create(**split, hour=when)
    HourPage.objects.create(**split, address=address, hour=when)
    # Looked at for today, so the worker that makes the export has nothing to add after it.
    log = CrawlerLog(workspace=workspace, site=site, looked=timezone.now().astimezone(UTC).date())
    log.give(f"oo_log_{tag}-sentinel")
    log.save()
    mine = {"workspace": workspace, "log": log}
    upload_row = LogUpload.objects.create(**mine, name=f"{tag}.log", touched=when)
    LogBatch.objects.create(**mine, upload=upload_row, rows=[], received=when)
    LogDay.objects.create(**mine, day=when.date(), added=when)
    asked = CrawledAddress.objects.create(
        **mine, digest=uuid.uuid4(), host=f"{tag}.example.com", path="/a", page=True
    )
    seen = {**mine, "crawler": "googlebot", "status": 200}
    CrawlerRequest.objects.create(**seen, address=asked, at=when, digest=uuid.uuid4())
    CrawlerDay.objects.create(**seen, day=when.date(), requests=1, last_at=when, page=True)
    CrawlerPageDay.objects.create(**seen, day=when.date(), requests=1, last_at=when, address=asked)
    visited = AnalyticsProperty.objects.create(
        workspace=workspace, number="123456789", name=f"{tag} visits", status="done", blind=["a grant"]
    )
    SiteAnalytics.objects.create(workspace=workspace, site=site, property=visited)
    NotFoundTitles.objects.create(workspace=workspace, site=site, titles=["page not found"])
    of_visited = {"workspace": workspace, "property": visited}
    AnalyticsPart.objects.create(
        **of_visited, kind="landing", day=when.date(), imported=when, asked=when, revenue_hidden=True
    )
    AnalyticsGap.objects.create(**of_visited, kind="landing-source", why="refused", until=when)
    place = AnalyticsPlace.objects.create(
        **of_visited, digest=f"{tag}-place", said_host=f"{tag}.example", said_path="/visited"
    )
    source = AnalyticsSource.objects.create(
        **of_visited, digest=f"{tag}-source", source=f"{tag} newsletter", medium="email"
    )
    # An account that isn't shown revenue: unknown, so null in the archive too.
    visits = {
        "sessions": 5, "engaged": 4, "seconds": 90, "new_people": 3, "key_events": 0.5, "revenue": None,
    }  # fmt: skip
    visits = {**of_visited, "day": when.date(), **visits}
    TotalDay.objects.create(**visits, people=5, active=4, views=9, scrolled=2)
    HostDay.objects.create(**visits, people=5, active=4, views=9, scrolled=2, host=f"{tag}.example")
    LandingDay.objects.create(**visits, place=place)
    LandingChannelDay.objects.create(**visits, place=place, channel="Email")
    LandingSourceDay.objects.create(**visits, place=place, source=source)
    LandingCountryDay.objects.create(**visits, place=place, country="AU")
    LandingDeviceDay.objects.create(**visits, place=place, device="mobile")
    PageViewDay.objects.create(
        **of_visited, day=when.date(), place=place, views=9, people=5, seconds=90, scrolled=2, key_events=1
    )
    KeyEventDay.objects.create(**of_visited, day=when.date(), place=place, event="sign_up", key_events=1)
    NotFoundDay.objects.create(
        **of_visited,
        day=when.date(),
        place=place,
        title="Page not found",
        came=f"{tag}.example/",
        views=2,
        people=1,
    )
    bing_key = _fill_bing(workspace, site, tag, when)
    return {
        "brief": brief,
        "upload": upload,
        "secrets": [
            link.token,
            invite_token,
            invite_hash,
            reset_token,
            reset_hash,
            api_secret,
            token_row.token_hash,
            webhook.secret,
            # Sealed is not safe to hand over either: with the link key it is the secret.
            webhook.secret_sealed,
            *google,
            app_password,
            connection_row.password_sealed,
            f"oo_log_{tag}-sentinel",
            log.token_hash,
            log.token_sealed,
            *bing_key,
        ],
    }


@pytest.fixture
def two_workspaces(owner, tmp_path):
    """Workspace A (set up through the app, signed in as `owner`) and an unrelated B."""
    a = Workspace.objects.get()
    sam = User.objects.get(email=OWNER["email"].lower())
    b_org = Organisation.objects.create(name="Bravo org")
    b = Workspace.objects.create(organisation=b_org, name="Bravo workspace")
    b_owner = _person(b, "bravo@example.com", "owner")
    member = _person(a, "member@example.com")
    shared = _person(a, "shared@example.com")
    _person(b, "shared@example.com")
    # Someone removed from A earlier: inactive, no membership, still the author of A's rows.
    former = User.objects.create_user("former@example.com", PASSWORD, name="Former", is_active=False)
    filled_a = _fill(a, sam, "alpha")
    Brief.objects.create(workspace=a, keyword="by former", country="AU", created_by=former)
    filled_b = _fill(b, b_owner, "bravo")
    return {
        "a": a,
        "b": b,
        "sam": sam,
        "b_owner": b_owner,
        "member": member,
        "shared": shared,
        "former": former,
        "filled_a": filled_a,
        "filled_b": filled_b,
    }


def _rows(model: type[models.Model], workspace: Workspace) -> models.QuerySet:
    if model is Organisation:
        return Organisation.objects.filter(id=workspace.organisation_id)
    if model is Workspace:
        return Workspace.objects.filter(id=workspace.id)
    field = workspace_field(model)
    if field is not None:
        return model.objects.filter(**{field: workspace})
    return model.objects.filter(organisation_id=workspace.organisation_id)


def start_export(client: Client):
    """Ask for an export of the workspace the client's page shows, as the app does."""
    listed = client.get("/api/workspace/exports")
    workspace = listed.json()["workspace_id"] if listed.status_code == 200 else str(uuid.uuid4())
    return send(client, "post", "/api/workspace/exports", {"workspace": workspace})


def _export(client: Client) -> tuple[dict[str, bytes], str]:
    started = start_export(client)
    assert started.status_code == 202, started.content
    call_command("runworker", "--once")
    listed = client.get("/api/workspace/exports").json()["exports"]
    ready = next(e for e in listed if e["id"] == started.json()["id"])
    assert ready["status"] == "ready", ready
    got = client.get(f"/api/workspace/exports/{ready['id']}/download")
    assert got.status_code == 200
    assert got["Content-Type"] == "application/zip"
    assert got["Cache-Control"] == "no-store"
    body = b"".join(got.streaming_content)
    assert len(body) == ready["size"]
    with zipfile.ZipFile(io.BytesIO(body)) as archive:
        names = archive.namelist()
        # A name used twice would overwrite a file when the archive is unpacked.
        assert len(names) == len(set(names)), sorted(n for n in names if names.count(n) > 1)
        files = {name: archive.read(name) for name in names}
    root = next(iter(files)).split("/")[0]
    return {name.removeprefix(root + "/"): data for name, data in files.items()}, ready["id"]


# --- every model is decided ---------------------------------------------------


def test_every_tenant_model_is_exported_or_left_out_on_purpose():
    tenant = set(tenant_models())
    decided = set(IN_ARCHIVE) | set(LEFT_OUT)
    assert not set(IN_ARCHIVE) & set(LEFT_OUT)
    missing = sorted(m.__name__ for m in tenant - decided)
    assert not missing, f"Add these to IN_ARCHIVE or LEFT_OUT in workspaces/archive.py: {missing}"
    assert not decided - tenant


def test_the_fixture_builds_every_tenant_model(two_workspaces):
    for model in tenant_models():
        for key in ("a", "b"):
            assert _rows(model, two_workspaces[key]).exists(), f"_fill makes no {model.__name__} rows"


# --- export ---------------------------------------------------------------------


def test_a_filter_kept_private_is_not_in_the_export(owner, two_workspaces):
    made = SavedFilter.objects.get(workspace=two_workspaces["a"])
    SavedFilter.objects.filter(id=made.id).update(shared=False)
    files, _ = _export(owner)
    assert json.loads(files["saved-filters.json"]) == []


def test_export_holds_every_table_for_this_workspace_and_nothing_from_another(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    # As it was when asked: the worker goes on to other jobs after the export, and those write too.
    there = {model: list(_rows(model, a)) for model in IN_ARCHIVE}
    files, _ = _export(owner)

    for model, file in IN_ARCHIVE.items():
        text = files[file].decode()
        for row in there[model]:
            wanted = str(row.user_id) if model is Membership else str(row.pk)
            if model is Organisation:
                wanted = row.name
            if model is BriefAssignment:
                # Written by who the guest is, not by the row's own id.
                wanted = str(row.membership.user_id)
            assert wanted in text, f"{model.__name__} {wanted} missing from {file}"

    # Nothing of B's: no id of any row, account or the names, in any file.
    foreign = {b.name, b.organisation.name, "bravo"}
    for model in tenant_models():
        # Rows with a number for an id are matched by what they point at instead.
        foreign.update(str(pk) for pk in _rows(model, b).values_list("pk", flat=True) if len(str(pk)) == 36)
    foreign.add(str(two_workspaces["b_owner"].id))
    for name, data in files.items():
        for needle in foreign:
            assert needle.encode() not in data, f"{needle!r} from another workspace found in {name}"

    people = json.loads(files["people.json"])
    assert {p["email"] for p in people} == {
        "sam@example.com",
        "member@example.com",
        "shared@example.com",
        "alpha-guest@example.com",
    }
    assert set(people[0]) == {"id", "name", "email", "role", "joined"}
    assert json.loads(files["workspace.json"])["score_split"] == {
        "coverage": 65,
        "usage": 10,
        "structure": 25,
    }

    upload = two_workspaces["filled_a"]["upload"]
    assert files[f"images/{upload.id}.png"] == bytes(upload.data)
    markdown = next(data.decode() for name, data in files.items() if name.startswith("drafts/"))
    assert "# alpha heading" in markdown and "**alpha paragraph**" in markdown
    assert f"](../images/{upload.id}.png)" in markdown
    assert 'title: "alpha title"' in markdown
    assert any(n.startswith("writers-briefs/") and b"alpha instructions" in d for n, d in files.items())
    assert "README.txt" in files and "manifest.json" in files


def test_no_secret_or_token_appears_in_the_archive(owner, two_workspaces, monkeypatch):
    monkeypatch.setenv("DATAFORSEO_LOGIN", "dfs-login-sentinel")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "dfs-password-sentinel")
    monkeypatch.setenv("FIRECRAWL_API_KEY", SEARCH_KEY)
    _sign_in("member@example.com")
    # A key pasted into the workspace's name, after a line break.
    api_secret = two_workspaces["filled_a"]["secrets"][5]
    Workspace.objects.filter(id=two_workspaces["a"].id).update(name=f"Acme\n{api_secret}")
    files, _ = _export(owner)

    secrets = ["dfs-login-sentinel", "dfs-password-sentinel", SEARCH_KEY, settings.SECRET_KEY]
    secrets += two_workspaces["filled_a"]["secrets"] + two_workspaces["filled_b"]["secrets"]
    secrets += [u.password for u in User.objects.all()]
    secrets += [s.session_key for s in Session.objects.all()]
    # An image's key opens it for anyone (decision 0041).
    secrets += [key for key in Upload.objects.values_list("key", flat=True)]
    assert Session.objects.count() >= 2 and Upload.objects.exists()
    for name, data in files.items():
        for secret in secrets:
            # As written, as Markdown escapes it, and as JSON escapes a line break before it.
            for form in {secret, secret.replace("_", "\\_"), f"\\n{secret}"}:
                assert form.encode() not in data, f"a secret was written to {name}"
            assert secret.lower() not in name.lower(), f"a secret is in the file name {name}"
        if name.endswith(".json"):
            text = data.decode()
            for key in (
                '"password"',
                '"password_sealed"',
                '"token"',
                '"token_hash"',
                '"token_sealed"',
                '"secret"',
                '"secret_sealed"',
                '"session"',
                '"session_',
            ):
                assert key not in text, f"{key} in {name}"


def test_only_owners_can_export_or_download(owner, two_workspaces):
    member = _sign_in("member@example.com")
    _, export_id = _export(owner)
    assert start_export(member).status_code == 403
    assert member.get("/api/workspace/exports").status_code == 403
    assert member.get(f"/api/workspace/exports/{export_id}/download").status_code == 403
    assert Client().get(f"/api/workspace/exports/{export_id}/download").status_code == 401


def test_a_download_is_only_for_the_owner_who_asked(owner, two_workspaces):
    _, export_id = _export(owner)
    Membership.objects.filter(user=two_workspaces["member"]).update(role="owner")
    other_owner = _sign_in("member@example.com")
    assert other_owner.get("/api/workspace/exports").json()["exports"] == []
    assert other_owner.get(f"/api/workspace/exports/{export_id}/download").status_code == 404
    # The owner of another workspace cannot reach it either.
    assert (
        _sign_in("bravo@example.com").get(f"/api/workspace/exports/{export_id}/download").status_code == 404
    )
    # Nor can the person who asked once they are no longer an owner.
    Membership.objects.filter(user=two_workspaces["sam"]).update(role="member")
    assert owner.get(f"/api/workspace/exports/{export_id}/download").status_code == 403


def test_a_download_expires_and_is_then_deleted(owner, two_workspaces):
    _, export_id = _export(owner)
    WorkspaceExport.objects.filter(id=export_id).update(expires=timezone.now() - timedelta(seconds=1))
    assert owner.get(f"/api/workspace/exports/{export_id}/download").status_code == 404
    exports.purge_expired()
    assert not WorkspaceExport.objects.filter(id=export_id).exists()
    assert not ExportPart.objects.filter(export_id=export_id).exists()


def test_a_second_request_while_one_is_running_returns_the_same_export(owner, two_workspaces):
    first = start_export(owner).json()
    second = start_export(owner).json()
    assert first["id"] == second["id"]
    assert Job.objects.filter(kind=exports.JOB_KIND).count() == 1


def test_a_large_archive_is_kept_in_parts(owner, two_workspaces, monkeypatch):
    monkeypatch.setattr(exports, "PART_SIZE", 64)
    files, export_id = _export(owner)
    assert ExportPart.objects.filter(export_id=export_id).count() > 1
    assert "briefs.json" in files


# --- delete ---------------------------------------------------------------------


def test_only_an_owner_can_delete_and_must_type_the_name(owner, two_workspaces):
    member = _sign_in("member@example.com")
    name = two_workspaces["a"].name
    a = str(two_workspaces["a"].id)
    assert send(member, "post", "/api/workspace/delete", {"workspace": a, "name": name}).status_code == 403
    assert send(Client(), "post", "/api/workspace/delete", {"workspace": a, "name": name}).status_code == 401
    wrong = send(owner, "post", "/api/workspace/delete", {"workspace": a, "name": name.upper() + "x"})
    assert wrong.status_code == 400
    assert Workspace.objects.filter(id=two_workspaces["a"].id).exists()


def test_delete_removes_everything_in_the_workspace_and_nothing_else(owner, two_workspaces, tmp_path):
    a, b = two_workspaces["a"], two_workspaces["b"]
    cached = Path(tmp_path / "cache" / "serp" / "shared.json")
    cached.parent.mkdir(parents=True)
    cached.write_text("{}")
    member = _sign_in("member@example.com")
    shared = _sign_in("shared@example.com")
    bravo = _sign_in("bravo@example.com")
    before_b = {m: _rows(m, b).count() for m in tenant_models()}
    a_ids = {m: list(_rows(m, a).values_list("pk", flat=True)) for m in tenant_models()}

    res = send(owner, "post", "/api/workspace/delete", {"workspace": str(a.id), "name": a.name})
    assert res.status_code == 204, res.content

    for model, ids in a_ids.items():
        assert not model.objects.filter(pk__in=ids).exists(), f"{model.__name__} rows left behind"
    assert {m: _rows(m, b).count() for m in tenant_models()} == before_b
    assert Job.objects.filter(workspace=b, status=Job.Status.QUEUED).exists()
    assert cached.exists()

    # People only in A are gone; someone also in B keeps that and nothing else.
    for key in ("sam", "member", "former"):
        assert not User.objects.filter(id=two_workspaces[key].id).exists(), key
    assert list(
        Membership.objects.filter(user=two_workspaces["shared"]).values_list("organisation_id", flat=True)
    ) == [b.organisation_id]
    assert User.objects.filter(id=two_workspaces["b_owner"].id).exists()

    # Everyone signed in to A with nowhere else to work is signed out. Someone also in
    # B continues there (decision 0051).
    assert shared.get("/api/session").json()["workspace"]["id"] == str(b.id)
    for client in (owner, member):
        assert client.get("/api/briefs").status_code == 401
    assert bravo.get("/api/briefs").status_code == 200
    assert send(_sign_in("shared@example.com"), "get", "/api/session").json()["workspace"]["id"] == str(b.id)


def test_a_job_running_when_its_workspace_is_deleted_finishes_quietly(owner, two_workspaces):
    a = two_workspaces["a"]
    Job.objects.filter(workspace=a).update(run_after=timezone.now())
    job = jobs.claim()
    assert job is not None and job.workspace_id == a.id
    with transaction.atomic():
        delete_workspace(lock(a.id))
    jobs.run(job)
    assert not Job.objects.filter(id=job.id).exists()
