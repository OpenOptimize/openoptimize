"""The reports of a site, for the people here. See docs/decisions/0233.

Like links, they are only for those who may see the figures."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone
from ninja import Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from accounts.models import Workspace
from googledata import performance
from googledata.models import Source
from sites import api as sites_api
from sites.models import Site

from . import brand, reports
from .api import NO_REPORT, NO_SITE, offered, refuse_figures, telling
from .holding import held
from .models import LinkEmail, SiteLink, SiteReport
from .sections import SECTIONS, Section
from .shows import About

router = Router(auth=django_auth)

CHANGED = "Someone else changed this report since you opened it. Open it again to see how it is now."


class ChangeIn(reports.ReportIn):
    # When it was last changed, as the one who changes it now saw it.
    updated: datetime | None = None


class ReportOut(Schema):
    id: UUID
    site_id: UUID
    title: str
    # None when another version kept it in a way this one can't read. It can be deleted.
    about: About | None
    sections: list[Section]
    fixed: bool
    kept_at: datetime | None
    made_by: str
    updated: datetime
    # How many links open it.
    links: int


class ReportSeenOut(Schema):
    report: ReportOut
    # What it says now. None when it can't be read.
    seen: reports.SeenOut | None
    # Why it says nothing now, if that may pass or can be changed.
    problem: str


class SectionKindOut(Schema):
    id: str
    name: str
    listed: bool
    change: bool
    # The kinds of search it can be about.
    types: list[str]


class KindOut(Schema):
    id: str
    position: bool
    devices: bool


class ReportsOut(Schema):
    reports: list[ReportOut]
    sections: list[SectionKindOut]
    types: list[KindOut]
    countries: list[tuple[str, str]]


def _out(report: SiteReport, links: int) -> dict:
    about, sections = reports.stored(report) or (None, [])
    return {
        "id": report.id,
        "site_id": report.site_id,
        "title": report.title,
        "about": about,
        "sections": sections,
        "fixed": report.fixed,
        "kept_at": report.kept_at,
        "made_by": report.created_by.name if report.created_by else "",
        "updated": report.updated,
        "links": links,
    }


def _reports(workspace: Workspace):
    # The site too: a row that names another workspace's must not show anything of it.
    own = SiteReport.objects.in_workspace(workspace).filter(site__workspace=workspace)
    return own.select_related("site", "created_by", "workspace")


def _links(workspace: Workspace, report_ids: list[UUID]) -> dict[UUID, int]:
    now, found = timezone.now(), dict.fromkeys(report_ids, 0)
    links = SiteLink.objects.in_workspace(workspace).filter(report_id__in=report_ids, revoked__isnull=True)
    for report_id, ends in links.values_list("report_id", "ends"):
        found[report_id] += ends is None or ends > now
    return found


def _one(workspace: Workspace, site_report_id: UUID) -> SiteReport:
    report = _reports(workspace).filter(id=site_report_id).first()
    if report is None:
        raise HttpError(404, NO_REPORT)
    return report


@router.get("/sites/{site_id}/site-reports", response=ReportsOut)
def list_reports(request: HttpRequest, site_id: UUID):
    workspace = allowed(request, Action.MANAGE).workspace
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, NO_SITE)
    rows = list(_reports(workspace).filter(site_id=site_id))
    links = _links(workspace, [row.id for row in rows])
    choices = offered(workspace, site_id, [])
    # A report on a kind of search with no figures left can still be changed.
    known = {kind["id"] for kind in choices["types"]}
    used = {setup[0].type for row in rows if (setup := reports.stored(row))} - known
    more = [
        {"id": s, "position": performance.places(s), "devices": "devices" in performance.lists(s)}
        for s in sorted(used)
    ]
    return {
        "reports": [_out(row, links[row.id]) for row in rows],
        "sections": [
            {
                "id": id_,
                "name": kind.name,
                "listed": kind.listed,
                "change": kind.change,
                "types": [source for source in Source.values if kind.has(Source(source))],
            }
            for id_, kind in SECTIONS.items()
        ],
        "types": [*choices["types"], *more],
        "countries": choices["countries"],
    }


@router.get("/site-reports/{site_report_id}", response=ReportSeenOut)
def get_report(request: HttpRequest, site_report_id: UUID):
    """The report as whoever has a link to it sees it, and how it is set up."""
    workspace = allowed(request, Action.MANAGE).workspace
    report = _one(workspace, site_report_id)
    problem = ""
    try:
        with telling():
            seen = reports.said(report)
    except HttpError as e:
        # It can still be changed or deleted.
        seen, problem = None, str(e)
    seen = seen and seen | {"brand": brand.of(workspace)}
    links = _links(workspace, [report.id])[report.id]
    return {"report": _out(report, links), "seen": seen, "problem": problem}


def _given(payload: reports.ReportIn) -> dict:
    refuse_figures(payload.about)
    reports.checked(payload)
    return {
        "title": payload.title.strip(),
        "about": payload.about.model_dump(mode="json"),
        "sections": [section.model_dump(mode="json") for section in payload.sections],
        "fixed": payload.fixed,
    }


def _kept(workspace: Workspace, site_id, payload: reports.ReportIn, was: SiteReport | None = None) -> dict:
    """Worked out before anything is locked: it can take a while."""
    if not payload.fixed:
        return {"kept": {}, "kept_at": None}
    with telling():
        kept, now = reports.keep(workspace, site_id, payload, was)
    # A note changed is no newer figure, and a figure added says its own day.
    return {"kept": kept, "kept_at": timezone.now() if now or was is None else was.kept_at}


@router.post("/sites/{site_id}/site-reports", response={201: ReportOut})
def create_report(request: HttpRequest, site_id: UUID, payload: reports.ReportIn):
    workspace = allowed(request, Action.MANAGE).workspace
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, NO_SITE)
    given = _given(payload) | _kept(workspace, site_id, payload)
    with transaction.atomic():
        held(request, workspace)
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, NO_SITE) from None
        report = SiteReport.objects.create(
            workspace=workspace, site_id=site_id, created_by=request.user, **given
        )
    return Status(201, _out(report, 0))


@router.put("/site-reports/{site_report_id}", response=ReportOut)
def change_report(request: HttpRequest, site_report_id: UUID, payload: ChangeIn):
    """Links to it stay, so whoever has one sees the change."""
    workspace = allowed(request, Action.MANAGE).workspace
    was = _one(workspace, site_report_id)
    # To the millisecond, as it was sent.
    if payload.updated and abs(payload.updated - was.updated) >= timedelta(milliseconds=1):
        raise HttpError(409, CHANGED)
    given = _given(payload) | _kept(workspace, was.site_id, payload, was)
    with transaction.atomic():
        held(request, workspace)
        report = _reports(workspace).select_for_update(of=("self",)).filter(id=site_report_id).first()
        if report is None:
            raise HttpError(404, NO_REPORT)
        # The figures kept were worked out from it as it was.
        if report.updated != was.updated:
            raise HttpError(409, CHANGED)
        for name, value in given.items():
            setattr(report, name, value)
        report.save(update_fields=[*given, "updated"])
    return _out(report, _links(workspace, [report.id])[report.id])


@router.delete("/site-reports/{site_report_id}", response={204: None})
def delete_report(request: HttpRequest, site_report_id: UUID):
    """Its links go with it."""
    workspace = allowed(request, Action.MANAGE).workspace
    with transaction.atomic():
        held(request, workspace)
        # The site first: deleting it takes these too, and a link to the report holds it as well.
        try:
            sites_api.hold(workspace.id, _one(workspace, site_report_id).site_id)
        except HttpError:
            raise HttpError(404, NO_REPORT) from None
        links = SiteLink.objects.in_workspace(workspace).filter(report_id=site_report_id)
        ids = list(links.select_for_update().order_by("id").values_list("id", flat=True))
        emailed = LinkEmail.objects.in_workspace(workspace).filter(link__in=ids)
        list(emailed.select_for_update().order_by("id").values_list("id", flat=True))
        report = _reports(workspace).select_for_update(of=("self",)).filter(id=site_report_id).first()
        if report is None:
            raise HttpError(404, NO_REPORT)
        # Deleted as they were locked, which Django's own cascade wouldn't do.
        for rows in (emailed, links):
            rows._raw_delete(rows.db)
        SiteReport.objects.in_workspace(workspace).filter(id=report.id).delete()
    return Status(204, None)
