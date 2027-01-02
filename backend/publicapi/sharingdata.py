"""The public API's reports and links of a site (docs/decisions/0236). Read only.

For the same tokens as the Search Console figures: those whose maker is an owner or an admin."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from django.http import HttpRequest
from django.utils import timezone
from ninja import Router, Schema
from ninja.errors import HttpError
from pydantic import Field

from accounts.access import Action
from sharing import reports
from sharing.api import NO_REPORT, telling
from sharing.models import SiteLink, SiteReport

from .searchdata import _site, _workspace

router = Router()


class SiteReportRow(Schema):
    id: UUID
    title: str
    fixed: bool = Field(
        description="True when its figures stay as at `kept_at`. If not, they follow the dates."
    )
    kept_at: datetime | None
    updated: datetime


class SiteReportSection(Schema):
    kind: str = Field(description="For example `totals`, `chart`, `pages` or `notes`.")
    heading: str
    text: str = Field(description="What someone wrote, for a note.")
    answer: dict | None = Field(
        description="Its figures, in a shape of its kind's own. Its `notes` say what they leave out. "
        "A figure that is null isn't known: it is not 0."
    )


class SiteReportFigures(Schema):
    id: UUID
    title: str
    site: str
    home: str
    source: str = Field(description="The kind of search, as in a Search Console query.")
    country: str
    device: str
    period: reports.SpanOut | None = Field(description="Null when there are no figures for its dates.")
    compared_with: reports.SpanOut | None
    fixed: bool
    kept_at: datetime | None = Field(description="When its figures were worked out, if they are fixed.")
    filtered: bool = Field(description="Whether it is about only some of the site's pages or searches.")
    sections: list[SiteReportSection]


class SharedLinkRow(Schema):
    """Without its address, which would open it for anyone, and without who it is emailed to."""

    id: UUID
    name: str = Field(description="Who it is for, as written in the app.")
    report_id: UUID | None = Field(description="The report it opens. Null for a link to figures.")
    has_password: bool
    open: bool = Field(description="False once it was turned off or its end date passed.")
    created: datetime
    ends: datetime | None
    last_used: datetime | None = Field(description="When it was last opened. Null if never.")


@router.get("/sites/{site_id}/site-reports", response=list[SiteReportRow], summary="List a site's reports")
def list_reports(request: HttpRequest, site_id: UUID):
    workspace, site = _site(request, site_id)
    return SiteReport.objects.in_workspace(workspace).filter(site=site)


@router.get("/site-reports/{site_report_id}", response=SiteReportFigures, summary="Read what a report says")
def read_report(request: HttpRequest, site_report_id: UUID):
    """The same figures and notes as in the app. It reads what has been imported and never calls Google.
    Read the `notes` of a section before using its figures."""
    workspace = _workspace(request, Action.MANAGE)
    own = SiteReport.objects.in_workspace(workspace).filter(site__workspace=workspace)
    report = own.select_related("site", "workspace").filter(id=site_report_id).first()
    if report is None:
        raise HttpError(404, NO_REPORT)
    with telling():
        said = reports.said(report)
    if said is None:
        raise HttpError(409, "This report was made by another version and can't be read. Build it again.")
    return {
        **said,
        "id": report.id,
        "source": said["type"],
        "compared_with": said["before"],
        "fixed": report.fixed,
        "kept_at": said["kept"],
        "filtered": bool(said["only"]),
    }


@router.get(
    "/sites/{site_id}/links", response=list[SharedLinkRow], summary="List the links that share a site"
)
def list_links(request: HttpRequest, site_id: UUID):
    """Every link to the site's figures or reports, newest first, ended ones too."""
    workspace, site = _site(request, site_id)
    now = timezone.now()
    return [
        {
            "id": link.id,
            "name": link.name,
            "report_id": link.report_id,
            "has_password": bool(link.password),
            "open": link.revoked is None and (link.ends is None or link.ends > now),
            "created": link.created,
            "ends": link.ends,
            "last_used": link.last_used,
        }
        for link in SiteLink.objects.in_workspace(workspace).filter(site=site)
    ]
