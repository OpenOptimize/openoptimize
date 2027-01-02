"""Write one workspace's data into a zip archive. See docs/decisions/0040.

Every model that belongs to a workspace is either written here (`IN_ARCHIVE`) or left
out for a stated reason (`LEFT_OUT`). A test fails when a new model is in neither, so
a table cannot be missed from the export without someone deciding it.

Rows are read through the workspace only, never around it.
"""

from __future__ import annotations

import json
import re
import unicodedata
import zipfile
from collections.abc import Iterable
from datetime import datetime
from typing import BinaryIO

from django.core.serializers.json import DjangoJSONEncoder
from django.db import models

from accounts.models import (
    BriefAssignment,
    Invite,
    Membership,
    Organisation,
    ResetLink,
    Workspace,
    WorkspaceAccess,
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
    empty_doc,
)
from briefs.uploads import _EXTENSIONS, link_key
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

from .markdown import to_markdown
from .models import ExportPart, WorkspaceExport
from .redact import Redactor, hash_share_token

FORMAT = 1

IN_ARCHIVE: dict[type[models.Model], str] = {
    Organisation: "workspace.json",
    Workspace: "workspace.json",
    Membership: "people.json",
    Invite: "invites.json",
    Brief: "briefs.json",
    Draft: "drafts.json",
    DraftVersion: "draft-versions.json",
    Upload: "images.json",
    ShareLink: "share-links.json",
    Folder: "folders.json",
    Tag: "tags.json",
    BriefTag: "brief-tags.json",
    CostRecord: "usage.json",
    Budget: "budget.json",
    BriefAssignment: "guests.json",
    Site: "sites.json",
    SiteScope: "site-scopes.json",
    SiteMarket: "site-markets.json",
    SiteSource: "site-sources.json",
    Property: "search-properties.json",
    SiteProperty: "search-site-properties.json",
    SearchDay: "search-days.json",
    SearchAddress: "search-addresses.json",
    SearchQuery: "search-queries.json",
    PageDay: "search-page-days.json",
    QueryDay: "search-query-days.json",
    SearchPart: "search-parts.json",
    SearchGap: "search-gaps.json",
    PropertyTotal: "search-property-totals.json",
    PropertyDay: "search-property-days.json",
    OwnQueryDay: "search-property-query-days.json",
    OwnQueryDeviceDay: "search-property-query-device-days.json",
    SourcePageDay: "search-source-page-days.json",
    PageDeviceDay: "search-page-device-days.json",
    SourceQueryDay: "search-source-query-days.json",
    QueryDeviceDay: "search-query-device-days.json",
    AppearanceDay: "search-appearance-days.json",
    QuerySplitDay: "search-query-split-days.json",
    OwnQuerySplitDay: "search-property-query-split-days.json",
    AppearanceTotal: "search-appearance-totals.json",
    AppearanceSplitDay: "search-appearance-split-days.json",
    AppearanceQueryDay: "search-appearance-query-days.json",
    BrandDay: "search-brand-days.json",
    BrandPageDay: "search-brand-page-days.json",
    BrandQueryDay: "search-brand-query-days.json",
    HourTotal: "search-hour-totals.json",
    HourPage: "search-hour-page-days.json",
    PageIndex: "index-pages.json",
    IndexChange: "index-changes.json",
    IndexDay: "index-days.json",
    Sitemap: "index-sitemaps.json",
    SitemapPage: "index-sitemap-pages.json",
    SiteVitals: "web-vitals-sites.json",
    PageVitals: "web-vitals-pages.json",
    AnalyticsProperty: "analytics-properties.json",
    SiteAnalytics: "analytics-site-properties.json",
    AnalyticsPart: "analytics-parts.json",
    AnalyticsGap: "analytics-gaps.json",
    AnalyticsPlace: "analytics-places.json",
    AnalyticsSource: "analytics-sources.json",
    TotalDay: "analytics-total-days.json",
    HostDay: "analytics-host-days.json",
    LandingDay: "analytics-landing-days.json",
    LandingChannelDay: "analytics-landing-channel-days.json",
    LandingSourceDay: "analytics-landing-source-days.json",
    LandingCountryDay: "analytics-landing-country-days.json",
    LandingDeviceDay: "analytics-landing-device-days.json",
    PageViewDay: "analytics-page-days.json",
    KeyEventDay: "analytics-key-event-days.json",
    NotFoundTitles: "analytics-not-found-titles.json",
    NotFoundDay: "analytics-not-found-days.json",
    Schedule: "schedules.json",
    Page: "pages.json",
    PageUrl: "page-urls.json",
    SitePage: "site-pages.json",
    PageKeyword: "page-keywords.json",
    DismissedPage: "dismissed-pages.json",
    SavedFilter: "saved-filters.json",
    BrandWords: "brand-words.json",
    SiteGroup: "page-and-keyword-groups.json",
    DismissedIdea: "dismissed-ideas.json",
    SavedReport: "saved-reports.json",
    FollowedSearch: "followed-searches.json",
    PageScore: "page-scores.json",
    SiteLink: "site-links.json",
    LinkEmail: "site-link-emails.json",
    Brand: "brand.json",
    SiteReport: "site-reports.json",
    KeywordBrief: "keyword-briefs.json",
    PageLink: "page-links.json",
    SiteChoice: "site-choices.json",
    OverviewLayout: "overview-layouts.json",
    SiteMove: "site-moves.json",
    GroupOfSites: "site-groups.json",
    GroupedSite: "grouped-sites.json",
    CrawlerLog: "crawler-logs.json",
    LogDay: "crawler-log-days.json",
    CrawledAddress: "crawled-addresses.json",
    CrawlerRequest: "crawler-requests.json",
    CrawlerDay: "crawler-days.json",
    CrawlerPageDay: "crawler-page-days.json",
    LinkCheck: "link-checks.json",
    Note: "notes.json",
    NotePage: "note-pages.json",
    SeoTest: "seo-tests.json",
    SeoTestPage: "seo-test-pages.json",
    PageVersion: "page-versions.json",
    Move: "page-moves.json",
    SiteCheck: "alert-checks.json",
    OwnAlert: "own-alerts.json",
    Alert: "alerts.json",
    PublishConnection: "publish-connections.json",
    Publication: "publications.json",
    PublishAttempt: "publish-attempts.json",
    PublishedMedia: "published-images.json",
    bing.BingSite: "bing-sites.json",
    bing.BingLink: "bing-site-links.json",
    **{model: f"bing-{model._meta.model_name}.json" for model in bing.FIGURES},
}

LEFT_OUT: dict[type[models.Model], str] = {
    SearchCount: "Counts made from the search figures, which are here.",
    KeptFilter: "Long filters that links to this server name. The saved ones are in saved-filters.json.",
    bing.BingKey: "A Bing Webmaster Tools API key is a credential. Add it again where you take the data.",
    ResetLink: "Password reset links are credentials, and only their hashes are stored.",
    Job: "The work queue is how the server runs builds, not workspace content.",
    LinkTargets: "Worked out from the brief and the site's pages, which are both here.",
    ApiToken: "Access tokens are credentials. Make new ones where you take the data.",
    Webhook: "Webhooks hold a signing secret. Add them again where you take the data.",
    Destination: "Where alerts go holds Slack addresses. Set them up again where you take the data.",
    Told: "News of alerts still to be sent goes with where it was to be sent.",
    WebhookDelivery: "The delivery log belongs to webhooks, which are left out.",
    ConnectAttempt: "Someone part way through connecting Google. It works only in their browser.",
    OrganisationConnection: "A Google connection is a credential. Connect again where you take the data.",
    WorkspaceConnection: "A Google connection is a credential. Connect again where you take the data.",
    ProvisionalDay: "Search Console figures Google may still change. They are replaced every few hours.",
    ProvisionalPage: "Search Console figures Google may still change. They are replaced every few hours.",
    LogBatch: "Crawler requests on their way to being counted, for a minute or so.",
    LogUpload: "How reading a log file went. What was in it is in the crawler files.",
    SiteShare: "How the day's checks of a property are shared out. It is worked out again each time.",
    SitemapCheck: "When Search Console was last asked for a site's sitemaps. It is asked again each day.",
    VitalsCheck: "How the last round of Core Web Vitals went. It goes round again each day.",
    SiteCount: "Added up from the Search Console figures, which are here day by day.",
    CountedDay: "Added up from the Search Console figures, which are here day by day.",
    WorkspaceExport: "Earlier exports are copies of the same data.",
    ExportPart: "Earlier exports are copies of the same data.",
    WorkspaceAccess: "Each person's role in the workspace is in people.json.",
}

# Google's own names for how a page stands in its index.
INDEX_WORDS = ("verdict", "robots", "indexing", "fetch", "rich", "crawled_as")

# Never written, whatever model they turn up on.
SECRET_FIELDS = {
    "token",
    "token_hash",
    "token_sealed",
    "secret",
    "secret_sealed",
    "password",
    "password_sealed",
    "key_sealed",
    "address_sealed",
}

UPLOAD_PATH = re.compile(r"^/api/uploads/([0-9a-fA-F-]{36})$")


def _slug(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60] or "brief"


def _named(model: type[models.Model], *more: str) -> set[str]:
    """A model's fields whose values the app chooses, not people: those with a fixed set
    of values. Short install keys are not looked for in them (see `redact`)."""
    return {f.name for f in model._meta.concrete_fields if f.choices} | set(more)


def _row(obj: models.Model, skip: Iterable[str] = ()) -> dict:
    """A row's columns as written, foreign keys as ids. The workspace is said once, not per row."""
    out = {}
    for field in obj._meta.concrete_fields:
        if field.name in skip or field.name in SECRET_FIELDS or field.name == "workspace":
            continue
        name = field.name if not field.is_relation else field.attname.removesuffix("_id")
        out[name] = getattr(obj, field.attname)
    return out


def _dumps(value) -> str:
    return json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False, indent=2)


def _compact(value) -> str:
    """A stored row on one line. Indenting it would add spaces for every level of a
    nested document, which grows with the square of its depth, not its size."""
    return json.dumps(value, cls=DjangoJSONEncoder, ensure_ascii=False, separators=(",", ":"))


class _JsonList:
    """Writes a JSON array one row at a time, so a large workspace is never held in memory."""

    def __init__(self, archive: zipfile.ZipFile, path: str, redactor: Redactor) -> None:
        self.path = path
        # Its size is not known in advance, and a workspace's drafts can pass 2 GiB.
        self.file = archive.open(path, "w", force_zip64=True)
        self.redactor = redactor
        self.first = True
        self.file.write(b"[")

    def add(self, row: dict, named: Iterable[str] = ()) -> None:
        self.file.write(("\n" if self.first else ",\n").encode())
        # Redacted value by value, then serialized: the JSON's own syntax is never touched.
        self.file.write(_compact(self.redactor.row(row, named)).encode())
        self.first = False

    def close(self) -> None:
        self.file.write(b"\n]\n" if not self.first else b"]\n")
        self.file.close()


def share_token_hashes(workspace: Workspace) -> list[str]:
    """What the redactor looks for to find the workspace's share link tokens: the hash
    of each token in lower case, so one in a lower-cased file name is found too.

    Read through the link's `token` attribute, never its columns: it is the stored token
    before decision 0042 and the unsealed copy after it. A link whose copy cannot be
    unsealed is looked for by its stored hash, as written.
    """
    found = []
    for model in (ShareLink, SiteLink):
        for link in model.objects.in_workspace(workspace).iterator(chunk_size=500):
            token = link.token
            if token:
                found.append(hash_share_token(token.lower()))
            elif stored := getattr(link, "token_hash", ""):
                found.append(stored)
    return found


def image_secrets(workspace: Workspace) -> list[str]:
    """Each image's key, and its key for each share link of its brief: either opens the
    image for anyone (decision 0041), so the redactor takes them out of any text."""
    links: dict[object, list[object]] = {}
    for link_id, brief_id in ShareLink.objects.in_workspace(workspace).values_list("id", "brief_id"):
        links.setdefault(brief_id, []).append(link_id)
    found = []
    rows = Upload.objects.in_workspace(workspace).values_list("brief_id", "key")
    for brief_id, key in rows.iterator(chunk_size=500):
        found.append(key)
        found += [link_key(key, link_id) for link_id in links.get(brief_id, [])]
    return found


def website_passwords(workspace: Workspace) -> list[str]:
    """The application passwords of its connected websites (decision 0068), so one pasted into a
    draft or a note is taken out too. The redactor keeps only a hash of each."""
    rows = PublishConnection.objects.in_workspace(workspace).filter(removed__isnull=True)
    return ["".join((row.password or "").split()) for row in rows]


def _is_empty(doc) -> bool:
    return not doc or doc == empty_doc()


def write(workspace: Workspace, out: BinaryIO, now: datetime) -> str:
    """Write the archive to `out` and return its folder name.

    Call it inside one REPEATABLE READ transaction, so every table is read as it
    stood at the same moment (see `exports.run`).
    """
    counts: dict[str, int] = {}
    # The workspace's share link tokens are never written, and are taken out of any
    # text that quotes them, along with anything else that looks like a credential.
    redactor = Redactor(
        share_token_hashes(workspace), image_secrets(workspace) + website_passwords(workspace)
    )
    root = f"openoptimize-{_slug(redactor.text(workspace.name))}-{now:%Y-%m-%d}"

    def path(name: str) -> str:
        # Names are built from ids and from titles already redacted, never redacted
        # afterward: a short install key must not change an id in a path.
        return f"{root}/{name}"

    def clean_doc(doc):
        # Before Markdown escapes the text, so a token is found however it is written.
        return redactor.deep(doc) if doc else doc

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:

        def text(name: str, content: str) -> None:
            # Every caller passes text built from values already redacted.
            archive.writestr(path(name), content)

        text(
            "workspace.json",
            _dumps(
                redactor.row(
                    {
                        "id": workspace.id,
                        "name": workspace.name,
                        "organisation": workspace.organisation.name,
                        "created": workspace.created,
                        "score_split": workspace.score_split(),
                        "ai_score_split": workspace.ai_split(),
                    }
                )
            ),
        )

        people = _JsonList(archive, path("people.json"), redactor)
        members = (
            Membership.objects.filter(
                organisation_id=workspace.organisation_id, user__is_active=True, suspended__isnull=True
            )
            .select_related("user")
            .order_by("created")
        )
        roles = dict(
            WorkspaceAccess.objects.filter(workspace_id=workspace.id).values_list("membership_id", "role")
        )
        for m in members:
            # Their role in this workspace; someone with none here is not in it.
            role = m.role if m.role in ("owner", "admin") else roles.get(m.id)
            if role is None:
                continue
            people.add(
                {
                    "id": m.user.id,
                    "name": m.user.name,
                    "email": m.user.email,
                    "role": role,
                    "joined": m.created,
                },
                {"role"},
            )
            counts["people"] = counts.get("people", 0) + 1
        people.close()

        invites = _JsonList(archive, path("invites.json"), redactor)
        for invite in Invite.objects.filter(workspace=workspace).order_by("created"):
            invites.add(_row(invite), _named(Invite))
            counts["invites"] = counts.get("invites", 0) + 1
        invites.close()

        # Uploaded images first, so drafts can point at their copies in the archive.
        image_files: dict[str, str] = {}
        images = _JsonList(archive, path("images.json"), redactor)
        upload_rows = Upload.objects.in_workspace(workspace).defer("data").order_by("created")
        for upload in upload_rows.iterator(chunk_size=200):
            file = f"images/{upload.id}.{_EXTENSIONS.get(upload.kind, 'bin')}"
            image_files[str(upload.id)] = file
            # The content type and the archive's own path are the app's, not people's.
            # The key opens the image for anyone, so it is a secret (decision 0041).
            images.add({**_row(upload, skip={"data", "key"}), "file": file}, _named(Upload, "kind", "file"))
            counts["images"] = counts.get("images", 0) + 1
        images.close()
        for upload_id, file in image_files.items():
            # One image at a time: a workspace's images can add up to more than memory.
            data = (
                Upload.objects.in_workspace(workspace)
                .filter(id=upload_id)
                .values_list("data", flat=True)
                .first()
            )
            if data is not None:
                archive.writestr(path(file), bytes(data), compress_type=zipfile.ZIP_STORED)

        def image_src(folder_depth: int):
            def src(value: str) -> str:
                found = UPLOAD_PATH.match(value)
                if found and found.group(1).lower() in image_files:
                    return "../" * folder_depth + image_files[found.group(1).lower()]
                return value

            return src

        # A zip takes one open file at a time, so each table is written as JSON first and
        # read again, a few columns at a time, for its Markdown.
        names: dict[str, str] = {}
        # A folder of another workspace (only a bad import ties one on) is not this archive's to name.
        own_folders = set(Folder.objects.in_workspace(workspace).values_list("id", flat=True))
        own_sites = set(Site.objects.in_workspace(workspace).values_list("id", flat=True))
        own_pages = set(Page.objects.in_workspace(workspace).values_list("id", flat=True))
        briefs = _JsonList(archive, path("briefs.json"), redactor)
        for brief in Brief.objects.in_workspace(workspace).order_by("created").iterator(chunk_size=50):
            # The whole id: two briefs with one title must never share a file name.
            names[str(brief.id)] = f"{_slug(redactor.text(brief.title or brief.keyword))}-{brief.id}"
            row = _row(brief)
            if row["folder"] not in own_folders:
                row["folder"] = None
            if row["site"] not in own_sites:
                row["site"] = None
            if row["page"] not in own_pages:
                row["page"] = None
            briefs.add(row, _named(Brief))
            counts["briefs"] = counts.get("briefs", 0) + 1
        briefs.close()
        writer_briefs = Brief.objects.in_workspace(workspace).only("id", "writer_brief").order_by("created")
        for brief in writer_briefs.iterator(chunk_size=50):
            if not _is_empty(brief.writer_brief):
                text(
                    f"writers-briefs/{names[str(brief.id)]}.md",
                    redactor.markdown(to_markdown(clean_doc(brief.writer_brief), image_src=image_src(1))),
                )

        drafts = _JsonList(archive, path("drafts.json"), redactor)
        for draft in Draft.objects.in_workspace(workspace).order_by("brief_id").iterator(chunk_size=50):
            drafts.add(_row(draft), _named(Draft))
            counts["drafts"] = counts.get("drafts", 0) + 1
        drafts.close()
        versions = _JsonList(archive, path("draft-versions.json"), redactor)
        kept = DraftVersion.objects.in_workspace(workspace).order_by("brief_id", "created", "id")
        for version in kept.iterator(chunk_size=20):
            versions.add(_row(version), _named(DraftVersion))
            counts["draft_versions"] = counts.get("draft_versions", 0) + 1
        versions.close()
        for draft in (
            Draft.objects.in_workspace(workspace)
            .only(
                "id",
                "brief_id",
                "doc",
                "seo_title",
                "description",
                "social_title",
                "social_description",
                "social_upload_id",
            )
            .iterator(chunk_size=50)
        ):
            text(
                f"drafts/{names.get(str(draft.brief_id), str(draft.brief_id))}.md",
                redactor.markdown(
                    to_markdown(
                        clean_doc(draft.doc),
                        title=redactor.text(draft.seo_title),
                        description=redactor.text(draft.description),
                        social_title=redactor.text(draft.social_title),
                        social_description=redactor.text(draft.social_description),
                        social_image=f"/api/uploads/{draft.social_upload_id}"
                        if draft.social_upload_id
                        else "",
                        image_src=image_src(1),
                    )
                ),
            )

        # Folders and tags by name; each brief names its folder in briefs.json, and its tags
        # are pairs of ids in brief-tags.json.
        for model, file, key in ((Folder, "folders.json", "folders"), (Tag, "tags.json", "tags")):
            listed = _JsonList(archive, path(file), redactor)
            for row in model.objects.in_workspace(workspace).order_by("created", "id"):
                listed.add(_row(row), _named(model))
                counts[key] = counts.get(key, 0) + 1
            listed.close()
        tagged = _JsonList(archive, path("brief-tags.json"), redactor)
        own_links = BriefTag.objects.in_workspace(workspace).filter(
            brief__workspace=workspace, tag__workspace=workspace
        )
        for row in own_links.order_by("brief_id", "tag_id"):
            tagged.add(_row(row), _named(BriefTag))
            counts["brief_tags"] = counts.get("brief_tags", 0) + 1
        tagged.close()

        listed_sites = _JsonList(archive, path("sites.json"), redactor)
        for site in Site.objects.in_workspace(workspace).order_by("created", "id"):
            listed_sites.add(_row(site), _named(Site))
            counts["sites"] = counts.get("sites", 0) + 1
        listed_sites.close()
        # A site's scopes, markets and sources, one file each and flat like every other table,
        # so their fixed values (a country, a language) are kept from short-key matching.
        # Only rows of this workspace's own sites.
        for model, file, fixed in (
            (SiteScope, "site-scopes.json", ()),
            (SiteMarket, "site-markets.json", ("country", "language")),
            (SiteSource, "site-sources.json", ()),
        ):
            listed = _JsonList(archive, path(file), redactor)
            for row in (
                model.objects.in_workspace(workspace)
                .filter(site__workspace=workspace)
                .order_by("site_id", "position", "id")
            ):
                listed.add(_row(row), _named(model, *fixed))
            listed.close()
        # The pages found on the workspace's sites, and every address each has been known by.
        pages_file = _JsonList(archive, path("pages.json"), redactor)
        for page in (
            Page.objects.in_workspace(workspace).order_by("first_seen", "id").iterator(chunk_size=500)
        ):
            pages_file.add(_row(page), _named(Page))
            counts["pages"] = counts.get("pages", 0) + 1
        pages_file.close()
        urls_file = _JsonList(archive, path("page-urls.json"), redactor)
        for url in (
            PageUrl.objects.in_workspace(workspace)
            .filter(page__workspace=workspace)
            .order_by("page_id", "id")
            .iterator(chunk_size=500)
        ):
            urls_file.add(_row(url), _named(PageUrl))
        urls_file.close()
        site_pages = _JsonList(archive, path("site-pages.json"), redactor)
        for row in (
            SitePage.objects.in_workspace(workspace)
            .filter(site__workspace=workspace, page__workspace=workspace)
            .order_by("site_id", "page_id")
            .iterator(chunk_size=500)
        ):
            site_pages.add(_row(row), _named(SitePage))
        site_pages.close()
        # The target keywords people chose (issue #441).
        keywords = _JsonList(archive, path("page-keywords.json"), redactor)
        for row in (
            PageKeyword.objects.in_workspace(workspace)
            .filter(site__workspace=workspace, page__workspace=workspace)
            .order_by("site_id", "page_id")
            .iterator(chunk_size=500)
        ):
            keywords.add(_row(row), _named(PageKeyword))
        keywords.close()

        dismissed = _JsonList(archive, path("dismissed-pages.json"), redactor)
        for row in (
            DismissedPage.objects.in_workspace(workspace)
            .filter(site__workspace=workspace, page__workspace=workspace)
            .order_by("site_id", "page_id")
            .iterator(chunk_size=500)
        ):
            dismissed.add(_row(row), _named(DismissedPage))
        dismissed.close()

        ideas = _JsonList(archive, path("dismissed-ideas.json"), redactor)
        for row in (
            DismissedIdea.objects.in_workspace(workspace)
            .filter(site__workspace=workspace)
            .order_by("site_id", "keyword")
            .iterator(chunk_size=500)
        ):
            ideas.add(_row(row), _named(DismissedIdea))
        ideas.close()

        reports = _JsonList(archive, path("saved-reports.json"), redactor)
        for row in (
            SavedReport.objects.in_workspace(workspace)
            .filter(site__workspace=workspace)
            .order_by("site_id", "name")
            .iterator(chunk_size=500)
        ):
            reports.add(_row(row), _named(SavedReport, "report"))
        reports.close()

        followed = _JsonList(archive, path("followed-searches.json"), redactor)
        for row in (
            FollowedSearch.objects.in_workspace(workspace)
            .filter(site__workspace=workspace)
            .order_by("site_id", "search", "id")
            .iterator(chunk_size=500)
        ):
            followed.add(_row(row), _named(FollowedSearch))
        followed.close()

        brand_words = _JsonList(archive, path("brand-words.json"), redactor)
        own = BrandWords.objects.in_workspace(workspace).filter(site__workspace=workspace)
        for row in own.order_by("site_id").iterator(chunk_size=100):
            brand_words.add(_row(row), _named(BrandWords))
        brand_words.close()

        grouped = _JsonList(archive, path("page-and-keyword-groups.json"), redactor)
        own = SiteGroup.objects.in_workspace(workspace).filter(site__workspace=workspace)
        for row in own.order_by("site_id", "kind", "name", "id").iterator(chunk_size=20):
            grouped.add(_row(row), _named(SiteGroup))
        grouped.close()

        # Only those shared: one that isn't is seen by nobody but whoever made it.
        saved = _JsonList(archive, path("saved-filters.json"), redactor)
        for row in (
            SavedFilter.objects.in_workspace(workspace)
            .filter(site__workspace=workspace, shared=True)
            .order_by("site_id", "name", "id")
            .iterator(chunk_size=100)
        ):
            saved.add(_row(row), _named(SavedFilter))
        saved.close()

        # How people arranged All sites and Overview (decisions 0220, 0221 and 0226).
        for model, own in (
            (SiteChoice, {"site__workspace": workspace}),
            (OverviewLayout, {}),
            (SiteMove, {"old__workspace": workspace, "new__workspace": workspace}),
            (GroupOfSites, {}),
            (GroupedSite, {"site__workspace": workspace, "group__workspace": workspace}),
        ):
            listed = _JsonList(archive, path(IN_ARCHIVE[model]), redactor)
            for row in (
                model.objects.in_workspace(workspace).filter(**own).order_by("id").iterator(chunk_size=500)
            ):
                listed.add(_row(row), _named(model))
            listed.close()

        # Content scores of live pages, and what was built to score them against (issue #442).
        scores = _JsonList(archive, path("page-scores.json"), redactor)
        for row in (
            PageScore.objects.in_workspace(workspace)
            .filter(site__workspace=workspace, page__workspace=workspace)
            .order_by("site_id", "page_id")
            .iterator(chunk_size=500)
        ):
            scores.add(_row(row), _named(PageScore))
        scores.close()
        built = _JsonList(archive, path("keyword-briefs.json"), redactor)
        for row in (
            KeywordBrief.objects.in_workspace(workspace)
            .order_by("keyword", "country", "language")
            .iterator(chunk_size=20)
        ):
            built.add(_row(row), _named(KeywordBrief))
        built.close()
        # What people wrote on the site's charts.
        for model, order in (
            (Note, ("site_id", "start", "id")),
            (NotePage, ("note_id", "key")),
            (SeoTest, ("site_id", "changed", "id")),
            (SeoTestPage, ("test_id", "key")),
            (PageVersion, ("page_id", "found")),
            (Move, ("old_key", "new_key", "id")),
        ):
            said = _JsonList(archive, path(IN_ARCHIVE[model]), redactor)
            rows = model.objects.in_workspace(workspace).order_by(*order)
            for row in rows.iterator(chunk_size=500):
                said.add(_row(row), _named(model))
            said.close()
        # The links on each page as last read (issue #259).
        page_links = _JsonList(archive, path("page-links.json"), redactor)
        for row in (
            PageLink.objects.in_workspace(workspace)
            .filter(page__workspace=workspace)
            .order_by("page_id", "position", "id")
            .iterator(chunk_size=500)
        ):
            page_links.add(_row(row), _named(PageLink))
        page_links.close()
        # What the addresses those links name answered (decision 0205).
        link_checks = _JsonList(archive, path("link-checks.json"), redactor)
        for row in LinkCheck.objects.in_workspace(workspace).order_by("address").iterator(chunk_size=500):
            link_checks.add(_row(row), _named(LinkCheck))
        link_checks.close()
        # What the site's checks found, and which of them are on (decision 0210).
        for model in (SiteCheck, Alert):
            listed = _JsonList(archive, path(IN_ARCHIVE[model]), redactor)
            rows = model.objects.in_workspace(workspace).filter(site__workspace=workspace)
            for row in rows.order_by("site_id", "id").iterator(chunk_size=200):
                listed.add(_row(row), _named(model, "check_name"))
            listed.close()
        listed = _JsonList(archive, path(IN_ARCHIVE[OwnAlert]), redactor)
        own = OwnAlert.objects.in_workspace(workspace).filter(site__workspace=workspace)
        for row in own.order_by("site_id", "id").iterator(chunk_size=200):
            listed.add(_row(row), _named(OwnAlert))
        listed.close()
        # What Search Console said (decision 0071): figures name their address and query by
        # number, as they are stored. Only rows tied to this workspace's own.
        for model, ties, fixed in (
            (Property, (), ("run",)),
            (SiteProperty, ("site", "property"), ()),
            (SearchDay, ("property",), ()),
            (SearchAddress, ("property",), ("digest",)),
            (SearchQuery, ("property",), ("digest",)),
            (PageDay, ("property", "address"), ("country",)),
            (QueryDay, ("property", "address", "query"), ("country",)),
            (SearchPart, ("property",), ()),
            (SearchGap, ("property",), ()),
            (PropertyTotal, ("property",), ()),
            (PropertyDay, ("property",), ("country", "device")),
            (OwnQueryDay, ("property", "query"), ("country",)),
            (OwnQueryDeviceDay, ("property", "query"), ("device",)),
            (SourcePageDay, ("property", "address"), ()),
            (PageDeviceDay, ("property", "address"), ("country", "device")),
            (SourceQueryDay, ("property", "address", "query"), ("country",)),
            (QueryDeviceDay, ("property", "address", "query"), ("device",)),
            (AppearanceDay, ("property", "address"), ("appearance",)),
            (QuerySplitDay, ("property", "address", "query"), ("country", "device")),
            (OwnQuerySplitDay, ("property", "query"), ("country", "device")),
            (AppearanceTotal, ("property",), ("appearance",)),
            (AppearanceSplitDay, ("property", "address"), ("country", "device", "appearance")),
            (AppearanceQueryDay, ("property", "address", "query"), ("country", "device", "appearance")),
            (BrandDay, ("property",), ("brand", "country", "device")),
            (BrandPageDay, ("property", "address"), ("brand", "country", "device")),
            (BrandQueryDay, ("property", "query"), ("brand",)),
            (HourTotal, ("property",), ()),
            (HourPage, ("property", "address"), ()),
            (PageIndex, ("page",), INDEX_WORDS),
            (IndexChange, ("page",), INDEX_WORDS),
            (IndexDay, ("site",), ()),
            (Sitemap, ("site",), ("key", "within", "kind")),
            (SitemapPage, ("sitemap", "page"), ()),
            (SiteVitals, ("site",), ("form",)),
            (PageVitals, ("page",), ("form",)),
            # The same from Google Analytics (decision 0141).
            (AnalyticsProperty, (), ("run", "account", "blind")),
            (SiteAnalytics, ("site", "property"), ()),
            (AnalyticsPart, ("property",), ()),
            (AnalyticsGap, ("property",), ()),
            (AnalyticsPlace, ("property",), ("digest",)),
            (AnalyticsSource, ("property",), ("digest",)),
            (TotalDay, ("property",), ()),
            (HostDay, ("property",), ()),
            (LandingDay, ("property", "place"), ()),
            (LandingChannelDay, ("property", "place"), ()),
            (LandingSourceDay, ("property", "place", "source"), ()),
            (LandingCountryDay, ("property", "place"), ("country",)),
            (LandingDeviceDay, ("property", "place"), ("device",)),
            (PageViewDay, ("property", "place"), ()),
            (KeyEventDay, ("property", "place"), ()),
            (NotFoundTitles, ("site",), ()),
            (NotFoundDay, ("property", "place"), ()),
            (Schedule, (), ("kind",)),
        ):
            listed = _JsonList(archive, path(IN_ARCHIVE[model]), redactor)
            own = {f"{tie}__workspace": workspace for tie in ties}
            # Someone has asked for these to be deleted, by name, and that is under way (0086).
            if model in (Property, AnalyticsProperty):
                own["deleting"] = None
            elif "property" in ties:
                own["property__deleting"] = None
            rows = model.objects.in_workspace(workspace).filter(**own).order_by("id")
            if model is Schedule:
                for one in (Property, AnalyticsProperty):
                    going = one.objects.in_workspace(workspace).filter(deleting__isnull=False)
                    rows = rows.exclude(subject__in=list(going.values_list("id", flat=True)))
            for row in rows.iterator(chunk_size=2000):
                # Which grant Google said it to is no use anywhere else.
                listed.add(_row(row, ("grant", "blind")), _named(model, *fixed))
            listed.close()

        # What crawlers asked the workspace's sites for (decision 0185), without any secret.
        for model, ties in (
            (CrawlerLog, ()),
            (LogDay, ("log",)),
            (CrawledAddress, ("log",)),
            (CrawlerRequest, ("log", "address")),
            (CrawlerDay, ("log",)),
            (CrawlerPageDay, ("log", "address")),
        ):
            listed = _JsonList(archive, path(IN_ARCHIVE[model]), redactor)
            own = {f"{tie}__workspace": workspace for tie in ties}
            # One whose site was deleted is being cleared out.
            own |= {"log__site__workspace": workspace} if ties else {"site__workspace": workspace}
            rows = model.objects.in_workspace(workspace).filter(**own).order_by("id")
            for row in rows.iterator(chunk_size=2000):
                listed.add(_row(row), _named(model, "crawler"))
            listed.close()

        # What Bing Webmaster Tools said (decision 0180): rows name their page and query by
        # number, as stored. Only rows tied to this workspace's own.
        for model, ties, fixed in (
            (bing.BingSite, (), ("run", "status")),
            (bing.BingLink, ("site", "bing_site"), ()),
            *(
                (model, ("bing_site",), ("digest", "method"))
                for model in bing.FIGURES
                if model is not bing.InboundLink
            ),
            (bing.InboundLink, ("page",), ("digest",)),
        ):
            listed = _JsonList(archive, path(IN_ARCHIVE[model]), redactor)
            own = {f"{tie}__workspace": workspace for tie in ties}
            for row in model.objects.in_workspace(workspace).filter(**own).order_by("id").iterator(2000):
                listed.add(_row(row), _named(model, *fixed))
            listed.close()

        # Where briefs were sent and what was sent (decision 0068), without any password.
        for model, file, key in (
            (PublishConnection, "publish-connections.json", "publish_connections"),
            (Publication, "publications.json", "publications"),
            (PublishAttempt, "publish-attempts.json", "publish_attempts"),
            (PublishedMedia, "published-images.json", "published_images"),
        ):
            listed = _JsonList(archive, path(file), redactor)
            rows = model.objects.in_workspace(workspace).order_by("created", "id")
            for found in rows.iterator(chunk_size=50):
                row = _row(found)
                # As for briefs above: a site or page of another workspace is not ours to name.
                if row.get("site") not in own_sites:
                    row.pop("site", None)
                if row.get("page") not in own_pages:
                    row.pop("page", None)
                listed.add(row, _named(model))
                counts[key] = counts.get(key, 0) + 1
            listed.close()

        links = _JsonList(archive, path("share-links.json"), redactor)
        for link in ShareLink.objects.in_workspace(workspace).order_by("created"):
            links.add(_row(link), _named(ShareLink))
            counts["share_links"] = counts.get("share_links", 0) + 1
        links.close()

        shared = _JsonList(archive, path("site-links.json"), redactor)
        for row in (
            SiteLink.objects.in_workspace(workspace).filter(site__workspace=workspace).order_by("created")
        ):
            shared.add(_row(row), _named(SiteLink))
        shared.close()

        emailed = _JsonList(archive, path("site-link-emails.json"), redactor)
        for row in LinkEmail.objects.in_workspace(workspace).filter(link__workspace=workspace).order_by("id"):
            emailed.add(_row(row), _named(LinkEmail))
        emailed.close()

        brand = _JsonList(archive, path("brand.json"), redactor)
        for row in Brand.objects.in_workspace(workspace):
            brand.add(_row(row), _named(Brand, "logo"))
        brand.close()

        written = _JsonList(archive, path("site-reports.json"), redactor)
        for row in (
            SiteReport.objects.in_workspace(workspace)
            .filter(site__workspace=workspace)
            .order_by("created")
            .iterator(chunk_size=50)
        ):
            written.add(_row(row), _named(SiteReport))
        written.close()

        # What was paid for, call by call (decision 0050). The keywords and addresses in
        # `what` are text people chose, so they are checked like any other.
        costs = _JsonList(archive, path("usage.json"), redactor)
        for record in (
            CostRecord.objects.in_workspace(workspace).order_by("at", "id").iterator(chunk_size=500)
        ):
            costs.add(_row(record), _named(CostRecord, "provider", "job_kind"))
            counts["usage"] = counts.get("usage", 0) + 1
        costs.close()
        budget = _JsonList(archive, path("budget.json"), redactor)
        for row in Budget.objects.in_workspace(workspace):
            budget.add(_row(row), _named(Budget))
        budget.close()
        guests = _JsonList(archive, path("guests.json"), redactor)
        people_ids = dict(
            Membership.objects.filter(organisation_id=workspace.organisation_id).values_list("id", "user_id")
        )
        for row in BriefAssignment.objects.filter(workspace_id=workspace.id).order_by("created", "id"):
            guests.add(
                {"brief": row.brief_id, "person": people_ids.get(row.membership_id), "assigned": row.created},
                set(),
            )
            counts["guests"] = counts.get("guests", 0) + 1
        guests.close()

        text(
            "manifest.json",
            _dumps(
                {
                    "format": FORMAT,
                    "exported": now,
                    "workspace": {"id": workspace.id, "name": redactor.text(workspace.name)},
                    "counts": counts,
                    "left_out": sorted(set(LEFT_OUT.values())),
                }
            ),
        )
        text("README.txt", README)
    return root


README = """OpenOptimize workspace export

workspace.json     The workspace's name and its score split.
people.json        Everyone in the workspace: name, email and role.
invites.json       Invites made, without their links.
briefs.json        Every brief, as built, with its instructions, its folder and
                   its site.
folders.json       The folders briefs are grouped in.
tags.json          The tags briefs carry.
sites.json         The websites briefs are written for.
site-scopes.json   The parts of the web each site covers or leaves out.
site-markets.json  The countries and languages each site is written for.
site-sources.json  Each site's sitemaps and pasted page addresses.
pages.json         The pages found on the sites, as last read, with their profiles.
page-urls.json     Every address each page has been known by.
site-pages.json    Which pages each site lists, as pairs of ids.
page-links.json    The links on each page as last read, with their anchor text.
link-checks.json   What each address those links name answered.
page-keywords.json     The target keyword chosen for each page.
page-scores.json       Each page's content scores.
keyword-briefs.json    What those scores were worked out against.
dismissed-pages.json   Pages taken off Opportunities.
dismissed-ideas.json   Ideas taken off Opportunities.
saved-reports.json     Reports saved under a name, with their settings.
notes.json         Notes about a day or a span on a site's charts.
note-pages.json    The page addresses each note is about.
page-versions.json What each page said from one read to the next, kept when it changed.
page-moves.json     Which addresses moved to another page, when, and whether that was undone.
seo-tests.json     Changes whose effect on clicks is measured. seo-test-pages.json has the
                   addresses each is of.
search-*.json      What was imported from Search Console. Figures name their address and
                   search by number: search-addresses.json and search-queries.json say
                   what each is. search-days.json lists the days of web search held whole,
                   and search-parts.json those of every other kind. Never add two files or
                   two sources together: they split the same clicks in different ways.
saved-filters.json    Filters saved under a name, for each site.
brand-words.json      The words that make a search a branded one, for each site.
page-and-keyword-groups.json  Groups of pages or searches, with their rules.
bing-*.json        What was imported from Bing Webmaster Tools. Never add two files of clicks
                   together: they split the same ones in different ways.
index-pages.json   What Google last answered about each page in its index, in full.
index-changes.json Every change in how a page stood in Google's index, and when it was seen.
index-days.json    How many of each site's pages were indexed, by day, and Google's reasons.
index-sitemaps.json       Each site's sitemaps, as Google and the last read had them.
index-sitemap-pages.json  Which pages each of those sitemaps held.
web-vitals-sites.json     Core Web Vitals for the host each site is on, as Google last gave them.
web-vitals-pages.json     The same for each page.
schedules.json     What is done again and again by itself, such as looking for new
                   days of one of the search-properties.json, and when it is next due.
analytics-*.json   What was imported from Google Analytics. Figures name their page and
                   source by number: analytics-places.json and analytics-sources.json say
                   what each is. analytics-parts.json lists each kind of each day held, and
                   what Google left out of it. Each file is the same visits split in another
                   way, so never add two up. An empty revenue is one that isn't known.
publish-connections.json  The websites drafts are sent to, without their passwords.
publications.json         Each brief's post on each of those websites.
publish-attempts.json     Every send: who, when, what was sent and what came back.
published-images.json     Which images are already in a website's media library.
brief-tags.json    Which brief carries which tag, as pairs of ids.
drafts.json        Every draft as the editor stores it (Tiptap JSON).
draft-versions.json  Earlier versions of each draft, as the editor stores them.
drafts/            Every draft as Markdown, with its SEO title and description.
writers-briefs/    Each brief's instructions as Markdown.
images.json        The images uploaded into drafts.
alerts.json        What the checks found on each site, and what became of it.
alert-checks.json  Which checks are on for each site, and the limits someone changed.
own-alerts.json    The alerts people set up for each site themselves.
images/            The image files.
share-links.json   Share links, without the part of the address that opens them.
usage.json         Every paid call to a search, AI answer or page service, and every
                   one the cache answered for nothing: when, what it cost in US
                   dollars, and the brief and person it was for.
budget.json        The monthly budget, if one was set.
guests.json        Which guests each brief is assigned to.
manifest.json      When this was made and how many of each there are.

Not included: passwords (your websites' included), sign-in sessions, access tokens, webhooks and their
secrets, your Bing keys, where alerts are sent, share link and invite tokens, reset links, the work
queue, and the install's search provider keys.
"""
