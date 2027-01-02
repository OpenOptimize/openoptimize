"""Permanently delete a workspace. See docs/decisions/0040.

Everything that belongs to the workspace goes: briefs, drafts, folders, tags, sites, uploads, share links,
invites, reset links, access tokens, webhooks and their log, publishing connections and their
history, Google connections, queued jobs and exports. Posts already sent to a website stay there.
Shared cache files under `.cache/` are not workspace data and stay.
"""

from __future__ import annotations

from collections.abc import Iterable
from uuid import UUID

from django.apps import apps
from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import IntegrityError, connection, transaction
from django.db.models import F, Q

from accounts.models import BriefAssignment, Membership, Organisation, Workspace, WorkspaceAccess
from alerts.models import Alert, Destination, OwnAlert, SiteCheck, Told
from analytics.models import FIGURES as ANALYTICS_FIGURES
from analytics.models import (
    AnalyticsGap,
    AnalyticsPart,
    AnalyticsPlace,
    AnalyticsProperty,
    AnalyticsSource,
    NotFoundTitles,
    SiteAnalytics,
)
from bing.models import FIGURES as BING_FIGURES
from bing.models import BingKey, BingLink, BingSite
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
from googledata.models import (
    SOURCE_FIGURES,
    ConnectAttempt,
    OrganisationConnection,
    PageDay,
    Property,
    ProvisionalDay,
    ProvisionalPage,
    QueryDay,
    SearchAddress,
    SearchDay,
    SearchGap,
    SearchPart,
    SearchQuery,
    SiteProperty,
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
from webvitals.models import PageVitals, SiteVitals, VitalsCheck

from .models import ExportPart, WorkspaceExport
from .tenancy import tenant_models, user_fields, workspace_field

# The order decision 0038 locks these rows in. A delete takes them all in this order
# before it deletes any, so a save, build or delivery that locks some of them in the same
# order either finishes first or waits for the delete and then finds them gone.
LOCK_ORDER = (
    Job,
    Folder,
    Tag,
    Site,
    SiteScope,
    SiteMarket,
    SiteSource,
    Page,
    PageUrl,
    SitePage,
    PageKeyword,
    DismissedPage,
    DismissedIdea,
    SavedReport,
    FollowedSearch,
    SearchCount,
    SavedFilter,
    KeptFilter,
    BrandWords,
    SiteGroup,
    PageScore,
    Brand,
    SiteLink,
    LinkEmail,
    SiteReport,
    KeywordBrief,
    PageLink,
    # Not what it holds, as with the figures below.
    CrawlerLog,
    LinkCheck,
    Note,
    NotePage,
    Move,
    PageVersion,
    SeoTest,
    SeoTestPage,
    PublishConnection,
    # Only a job that holds the workspace writes the rest of what Google said of its pages.
    SiteShare,
    # Not the figures: only a job that holds the workspace writes them, and there are millions.
    SiteProperty,
    Property,
    NotFoundTitles,
    SiteAnalytics,
    AnalyticsProperty,
    BingLink,
    BingSite,
    BingKey,
    Schedule,
    Brief,
    ShareLink,
    BriefTag,
    Draft,
    DraftVersion,
    LinkTargets,
    Upload,
    Publication,
    PublishAttempt,
    PublishedMedia,
    OwnAlert,
    SiteCheck,
    Alert,
    Destination,
    Told,
    Webhook,
    WebhookDelivery,
)

# Children before parents. Any model not named here is still swept up after these.
ORDER = (
    Told,
    Destination,
    WebhookDelivery,
    Webhook,
    ApiToken,
    ConnectAttempt,
    WorkspaceConnection,
    Job,
    Schedule,
    ExportPart,
    WorkspaceExport,
    ShareLink,
    PublishAttempt,
    PublishedMedia,
    Publication,
    PublishConnection,
    LinkTargets,
    DraftVersion,
    # A draft's featured image points at an upload, so the draft goes first.
    Draft,
    Upload,
    BriefTag,
    BriefAssignment,
    WorkspaceAccess,
    Brief,
    QueryDay,
    PageDay,
    *SOURCE_FIGURES,
    ProvisionalPage,
    ProvisionalDay,
    SearchDay,
    SearchPart,
    SearchGap,
    SearchQuery,
    SearchAddress,
    CountedDay,
    SiteCount,
    SiteChoice,
    OverviewLayout,
    SiteMove,
    GroupedSite,
    GroupOfSites,
    SiteProperty,
    Property,
    Brand,
    LinkEmail,
    SiteLink,
    SiteReport,
    CrawlerRequest,
    CrawlerPageDay,
    CrawlerDay,
    CrawledAddress,
    LogBatch,
    LogUpload,
    LogDay,
    CrawlerLog,
    SiteShare,
    IndexDay,
    SitemapPage,
    Sitemap,
    SitemapCheck,
    IndexChange,
    PageIndex,
    PageVitals,
    SiteVitals,
    VitalsCheck,
    *ANALYTICS_FIGURES,
    AnalyticsPart,
    AnalyticsGap,
    AnalyticsPlace,
    AnalyticsSource,
    NotFoundTitles,
    SiteAnalytics,
    AnalyticsProperty,
    *BING_FIGURES,
    BingLink,
    BingSite,
    BingKey,
    NotePage,
    Note,
    Move,
    PageVersion,
    SeoTestPage,
    SeoTest,
    Alert,
    SiteCheck,
    OwnAlert,
    SitePage,
    PageKeyword,
    DismissedPage,
    DismissedIdea,
    SavedReport,
    FollowedSearch,
    SearchCount,
    SavedFilter,
    KeptFilter,
    BrandWords,
    SiteGroup,
    PageScore,
    KeywordBrief,
    PageLink,
    LinkCheck,
    PageUrl,
    Page,
    SiteSource,
    SiteMarket,
    SiteScope,
    Site,
    Tag,
    Folder,
)


def people_touched(workspace: Workspace) -> set[UUID]:
    """Everyone the workspace's rows name: its members, the authors of its rows, and
    whoever accepted its invites, including people since removed from it. An invite
    never accepted names nobody: its email may belong to someone in another workspace."""
    found = set(
        Membership.objects.filter(organisation_id=workspace.organisation_id).values_list("user_id", flat=True)
    )
    # It goes with the organization's last workspace, and may be all that names them.
    found.update(
        OrganisationConnection.objects.filter(organisation_id=workspace.organisation_id)
        .exclude(connected_by=None)
        .values_list("connected_by_id", flat=True)
    )
    for model in tenant_models():
        field = workspace_field(model)
        if field is None:
            continue
        for column in user_fields(model):
            found.update(
                model.objects.filter(**{field: workspace})
                .exclude(**{column: None})
                .values_list(column, flat=True)
                .order_by()
                .distinct()
            )
    return found


def lock_people(user_ids: Iterable[UUID]) -> None:
    """Hold these accounts FOR UPDATE until the delete commits, in id order.

    Whether an account is kept depends on what other workspaces hold. Anything that
    adds to that (an invite accepted elsewhere, another workspace's delete) takes the
    same rows first, so it either finishes before `still_needed` looks or waits and then
    finds the account gone.
    """
    list(
        get_user_model()
        .objects.select_for_update()
        .filter(id__in=set(user_ids))
        .order_by("id")
        .values_list("id", flat=True)
    )


class Mixed(Exception):
    """Rows of this workspace and another point at each other."""


def _scope_column(model) -> tuple[str, str] | None:
    """The column that says whose a row is, and whether it holds a workspace or an
    organization id. None for a model that belongs to neither."""
    if model is Workspace:
        return "id", "workspace"
    if model is Organisation:
        return "id", "organisation"
    name = workspace_field(model)
    if name is not None:
        return model._meta.get_field(name).column, "workspace"
    for f in model._meta.concrete_fields:
        if f.is_relation and f.related_model is Organisation:
            return f.column, "organisation"
    return None


def tied_elsewhere(workspace: Workspace) -> list[str]:
    """Foreign keys between this workspace's rows and another workspace's, in either
    direction: a row here pointing there, or a row there pointing here.

    Deleting this workspace's rows breaks the first kind (another workspace loses a row
    its own row needs, such as a brief its draft) and the second (a row there is left
    pointing at nothing). Each check returns at most one workspace id, never a row.
    """
    ids = {"workspace": workspace.id, "organisation": workspace.organisation_id}
    found = []
    with connection.cursor() as cursor:
        for model in tenant_models():
            child = _scope_column(model)
            if child is None or child[1] != "workspace" or model is Workspace:
                continue
            for f in model._meta.concrete_fields:
                if not f.is_relation or f.related_model in (Workspace, Organisation):
                    continue
                parent = _scope_column(f.related_model)
                if parent is None:
                    continue
                table, other = model._meta.db_table, f.related_model._meta.db_table
                join = (
                    f'FROM "{table}" JOIN "{other}" AS p '
                    f'ON "{table}"."{f.column}" = p."{f.target_field.column}"'
                )
                here = f'"{table}"."{child[0]}"'
                there = f'p."{parent[0]}"'
                checks = [
                    (
                        f"SELECT {here} {join} WHERE {here} = %s AND {there} <> %s LIMIT 1",
                        [ids["workspace"], ids[parent[1]]],
                    )
                ]
                if parent[1] == "organisation":
                    # A row of a sibling workspace may point at a membership of the same
                    # organization (an access row, a guest's brief): that is not mixed. One
                    # in another organization's workspace is.
                    checks.append(
                        (
                            f'SELECT {here} {join} JOIN "{Workspace._meta.db_table}" AS w ON w."id" = {here} '
                            f'WHERE {there} = %s AND w."organisation_id" <> %s LIMIT 1',
                            [ids["organisation"], ids["organisation"]],
                        )
                    )
                else:
                    checks.append(
                        (
                            f"SELECT {here} {join} WHERE {there} = %s AND {here} <> %s LIMIT 1",
                            [ids[parent[1]], ids["workspace"]],
                        )
                    )
                for sql, params in checks:
                    cursor.execute(sql, params)
                    if cursor.fetchone() is not None:
                        found.append(f"{model.__name__}.{f.name}")
    return found


def _delete_rows(model, workspace: Workspace) -> None:
    """Delete the model's rows in this workspace and nothing else (rule 2 of decision
    0040): one statement on the table's own workspace column, with no cascade."""
    rows = model._base_manager.filter(**{workspace_field(model): workspace.id})
    rows._raw_delete(rows.db)


def check_constraints() -> None:
    """Check every deferred foreign key now. One left pointing at a deleted row means
    the data was tied to another workspace after all, and nothing is deleted."""
    with connection.cursor() as cursor:
        try:
            with transaction.atomic():
                cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        except IntegrityError as e:
            raise Mixed(str(e)) from e
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


def still_needed(user_ids: Iterable[UUID]) -> set[UUID]:
    """Of these people, those another workspace still has: as a member, or named on
    any of its rows. Deleting such an account would cascade into that workspace."""
    user_ids = set(user_ids)
    needed = set(
        Membership.objects.filter(user_id__in=user_ids)
        .values_list("user_id", flat=True)
        .order_by()
        .distinct()
    )
    # Every column in every model that names a person, hidden reverse names included.
    for model in apps.get_models():
        if model is Membership:
            continue
        for column in user_fields(model):
            needed.update(
                model._base_manager.filter(**{f"{column}__in": user_ids - needed})
                .values_list(column, flat=True)
                .order_by()
                .distinct()
            )
    return needed


def sign_out(user_ids: Iterable[UUID]) -> int:
    """End every session these people have, on any browser."""
    if settings.SESSION_ENGINE != "django.contrib.sessions.backends.db":
        return 0  # Other engines are not used; a deleted account's session ends with it anyway.
    wanted = {str(u) for u in user_ids}
    ended = [
        s.session_key for s in Session.objects.iterator() if s.get_decoded().get("_auth_user_id") in wanted
    ]
    Session.objects.filter(session_key__in=ended).delete()
    return len(ended)


def delete_workspace(workspace: Workspace) -> None:
    """Delete the workspace and everything in it.

    Call inside a transaction that already holds the workspace row FOR UPDATE (see
    `lock`). It then takes the memberships (see `_lock_members` in the API) and the
    accounts, in the order of rule 1 in decision 0040. Raises `Mixed`, with nothing
    deleted, when this workspace's rows and another's point at each other.
    """
    organisation_id = workspace.organisation_id
    # Rule 1 of decision 0040: the workspace (held by the caller), the memberships, the
    # accounts, then everything else.
    list(
        Membership.objects.select_for_update()
        .filter(organisation_id=organisation_id)
        .order_by("id")
        .values_list("id", flat=True)
    )
    people = people_touched(workspace)
    lock_people(people)
    tied = tied_elsewhere(workspace)
    if tied:
        raise Mixed(", ".join(tied))

    for model in LOCK_ORDER:
        list(
            model._base_manager.select_for_update()
            .filter(**{workspace_field(model): workspace.id})
            .order_by("id")
            .values_list("id", flat=True)
        )
    rest = [m for m in tenant_models() if m not in ORDER and workspace_field(m) is not None]
    for model in (*ORDER, *rest):
        _delete_rows(model, workspace)
    gone = Workspace._base_manager.filter(id=workspace.id)
    gone._raw_delete(gone.db)

    # Someone removed whose only workspace this was could be restored from nowhere now:
    # their removal becomes final, as it would after 90 days (decision 0051). Owners and
    # admins reach every workspace, so theirs can still be restored from another.
    # Read as ids alone: whether any access row is left for them, not what one holds.
    stranded = set(
        Membership._base_manager.filter(
            organisation_id=organisation_id, suspended__isnull=False, role=Membership.Role.MEMBER
        )
        .exclude(id__in=WorkspaceAccess._base_manager.values("membership_id"))
        .values_list("user_id", flat=True)
    )
    if stranded:
        people.update(stranded)
        final = Membership._base_manager.filter(organisation_id=organisation_id, user_id__in=stranded)
        final._raw_delete(final.db)

    # Memberships belong to the organization. Each holds one workspace in this release,
    # so with its last workspace gone, the organization and its memberships go too.
    if not Workspace.objects.filter(organisation_id=organisation_id).exists():
        members = Membership._base_manager.filter(organisation_id=organisation_id)
        people.update(members.values_list("user_id", flat=True))
        members._raw_delete(members.db)
        google = OrganisationConnection._base_manager.filter(organisation_id=organisation_id)
        google._raw_delete(google.db)
        organisation = Organisation._base_manager.filter(id=organisation_id)
        organisation._raw_delete(organisation.db)
    check_constraints()

    # Someone who still works in another workspace, of this organization or any other, keeps
    # their sessions: nothing of theirs went, and the app moves them on by itself. This
    # workspace's access rows are gone already, so any row left is for a workspace that is.
    staying = set(
        Membership._base_manager.filter(suspended__isnull=True, user_id__in=people)
        .filter(
            Q(
                role__in=[Membership.Role.OWNER, Membership.Role.ADMIN],
                organisation_id__in=Workspace.objects.values("organisation_id"),
            )
            | Q(id__in=WorkspaceAccess._base_manager.values("membership_id"))
        )
        .values_list("user_id", flat=True)
    )
    ended = people - staying
    # Every session the others have ends, including one a sign-in still in flight
    # stores after this commits: it carries the old epoch, which no longer matches.
    get_user_model().objects.filter(id__in=ended).update(session_epoch=F("session_epoch") + 1)
    sign_out(ended)
    kept = still_needed(people)
    _delete_accounts(people - kept)
    # Someone kept only because another workspace's rows name them, with no workspace
    # left, is treated as if removed from their last one: their row stays as an author,
    # and an invite can bring them back.
    _deactivate(kept - set(Membership.objects.filter(user_id__in=kept).values_list("user_id", flat=True)))


def _delete_accounts(user_ids: set[UUID]) -> None:
    """Delete these accounts. `still_needed` has found nothing else naming them, so
    there is nothing to cascade to; only their group and permission links go with them."""
    if not user_ids:
        return
    user = get_user_model()
    for through in (user.groups.through, user.user_permissions.through):
        links = through._base_manager.filter(**{f"{user._meta.model_name}_id__in": user_ids})
        links._raw_delete(links.db)
    rows = user._base_manager.filter(id__in=user_ids)
    rows._raw_delete(rows.db)


def _deactivate(user_ids: set[UUID]) -> None:
    for person in get_user_model().objects.filter(id__in=user_ids, is_active=True):
        person.is_active = False
        person.set_unusable_password()
        person.save(update_fields=["is_active", "password"])


def lock(workspace_id) -> Workspace | None:
    """Take the workspace row FOR UPDATE: the first lock a delete takes."""
    return (
        Workspace.objects.select_for_update(of=("self",))
        .select_related("organisation")
        .filter(id=workspace_id)
        .first()
    )
