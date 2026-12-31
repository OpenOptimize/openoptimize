"""Links that show some of a site's figures without an account. See docs/decisions/0232.

`router` is for the people here, and only for those who may see the figures: a link hands them on.
`visitors` is for whoever holds a link, and never looks at who is signed in."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from uuid import UUID

from django.db import transaction
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja import Field, Query, Router, Schema, Status
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import AwareDatetime

from accounts import access
from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace, hold_workspace
from briefs import limits
from googledata import performance, query
from googledata.countries import two_letters
from sites import api as sites_api
from sites import icons
from sites.models import Site

from . import emails, gate, reports
from .models import LinkEmail, SiteLink, SiteReport
from .screens import SCREENS, AskedIn, shown
from .shows import About, OnlyOut, Shows, kept, told, view

router = Router(auth=django_auth)
visitors = Router()
stopping = Router()

NO_SITE = "That site is no longer here."
NO_REPORT = "That report is no longer here."
NO_LINK = "That link has ended, or is no longer here."
LONGEST = timedelta(days=3653)
NOT_NOW = "These figures can’t be shown right now. Try again later."


# --- the people here ----------------------------------------------------------------------


class SiteLinkIn(Schema):
    name: str = Field("", max_length=120, pattern=r"^[^\x00]*$")
    # One of these two. A link stays to what it was made for.
    shows: Shows | None = None
    report_id: UUID | None = None
    # Left out, it stays as it is. Empty takes it away.
    password: str | None = Field(None, max_length=128)
    ends: AwareDatetime | None = None
    # Who a link to a report is sent to, and when. Left out, it stays as it is. None stops it.
    email: emails.EmailIn | None = None


class EmailOut(Schema):
    to: list[str]
    every: str
    day: int
    next_on: date
    sent_at: datetime | None
    # How many asked not to get them.
    stopped: int
    # Why the last one wasn't sent.
    trouble: str


class CanEmailOut(Schema):
    # Why links can't be emailed from here, or nothing.
    why_not: str


class StopIn(Schema):
    token: str = Field(max_length=1000)


class SiteLinkOut(Schema):
    id: UUID
    # None when the link has ended, or was sealed with a link key this server no longer has.
    token: str | None
    name: str
    site_id: UUID
    site: str
    # None when it was made by a version that kept it another way. It opens nothing, and can be ended.
    shows: Shows | None
    # For a link to a report, which has nothing of its own to show.
    report_id: UUID | None
    report: str
    has_password: bool
    ends: datetime | None
    made_by: str
    created: datetime
    revoked: datetime | None
    last_used: datetime | None
    email: EmailOut | None


class ChoiceOut(Schema):
    id: str
    name: str


class KindOut(Schema):
    """A kind of search the site has figures for, and what a link can show of it."""

    id: str
    screens: list[ChoiceOut]
    position: bool
    devices: bool


class SiteLinksOut(Schema):
    links: list[SiteLinkOut]
    types: list[KindOut]
    # As Google writes one, and in two letters.
    countries: list[tuple[str, str]]


def _out(link: SiteLink) -> dict:
    return {
        "id": link.id,
        "token": None if link.revoked else link.token,
        "name": link.name,
        "site_id": link.site_id,
        "site": link.site.name,
        "shows": kept(link.shows),
        "report_id": link.report_id,
        "report": link.report.title if link.report else "",
        "has_password": bool(link.password),
        "ends": link.ends,
        "made_by": link.created_by.name if link.created_by else "",
        "created": link.created,
        "revoked": link.revoked,
        "last_used": link.last_used,
        "email": None if link.revoked else emails.said(link),
    }


def _links(workspace: Workspace):
    # The site too: a row that names another workspace's must not show its name.
    own = SiteLink.objects.in_workspace(workspace).filter(site__workspace=workspace)
    return own.select_related("site", "created_by", "report", "email")


@router.get("/site-links", response=list[SiteLinkOut])
def list_every_link(request: HttpRequest):
    """Every site's, ended ones too."""
    return [_out(link) for link in _links(allowed(request, Action.MANAGE).workspace)]


@router.get("/site-links/email", response=CanEmailOut)
def can_email(request: HttpRequest):
    allowed(request, Action.MANAGE)
    return {"why_not": emails.why_not()}


@router.get("/sites/{site_id}/links", response=SiteLinksOut)
def list_links(request: HttpRequest, site_id: UUID):
    workspace = allowed(request, Action.MANAGE).workspace
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, NO_SITE)
    links = list(_links(workspace).filter(site_id=site_id))
    return {"links": [_out(link) for link in links], **offered(workspace, site_id, links)}


def offered(workspace: Workspace, site_id: UUID, links: list[SiteLink]) -> dict:
    """The kinds of search and countries there are to choose from."""
    # One made when the site had figures for a kind of search can still be changed.
    used = {shows.type for link in links if (shows := kept(link.shows))}
    with telling():
        whole = Shows(screens=["chart"], measures=["clicks"], range="all")
        everything = view(workspace, site_id, whole).asked
        countries = performance.countries(workspace, site_id, everything) if everything else []
        now = performance.types(workspace, site_id)
        kinds = [
            {
                "id": source,
                "screens": [{"id": id_, "name": s.name} for id_, s in SCREENS.items() if s.has(source)],
                "position": performance.places(source),
                "devices": "devices" in performance.lists(source),
            }
            for source in [*now, *sorted(used - set(now))]
        ]
    return {"types": kinds, "countries": [(code, two_letters(code)) for code in countries]}


def held(request: HttpRequest, workspace: Workspace) -> None:
    """The workspace first, as every write (decision 0040), then whether they still may."""
    if not hold_workspace(workspace.id):
        raise HttpError(404, "Workspace not found")
    if not access.held_can(request.user.pk, Action.MANAGE, workspace):
        raise HttpError(403, refusal(Action.MANAGE))


def _checked(payload: SiteLinkIn) -> dict:
    if payload.ends and payload.ends <= timezone.now():
        raise HttpError(400, "Choose an end date that is still to come.")
    if payload.ends and payload.ends > timezone.now() + LONGEST:
        raise HttpError(400, "Choose an end date in the next 10 years, or none.")
    if payload.password and len(payload.password) < 8:
        raise HttpError(400, "Use a password of at least 8 characters.")
    given = {"name": payload.name.strip(), "ends": payload.ends}
    if (payload.shows is None) == (payload.report_id is None):
        raise HttpError(400, "Choose figures or a report to share, not both.")
    if payload.shows is None:
        return {**given, "shows": {}}
    refuse_figures(shows := payload.shows)
    screens = shown(shows)
    if not screens or set(shows.screens) != set(screens):
        raise HttpError(400, "Choose what the link shows.")
    return {**given, "shows": shows.dict() | {"screens": screens}}


def refuse_figures(shows: About) -> None:
    """Refuse what Google never gives for the kind of search."""
    if set(shows.measures) == {"position"} and not performance.places(shows.type):
        raise HttpError(400, "Google gives no position for this kind of search. Choose another figure.")
    if any(part.on == "query" for part in shows.only) and "queries" not in performance.lists(shows.type):
        raise HttpError(400, "Google gives no queries for this kind of search, so they can’t be filtered.")
    if shows.device and "devices" not in performance.lists(shows.type):
        raise HttpError(400, "Google doesn’t split this kind of search by device.")


@router.post("/sites/{site_id}/links", response={201: SiteLinkOut})
def create_link(request: HttpRequest, site_id: UUID, payload: SiteLinkIn):
    workspace = allowed(request, Action.MANAGE).workspace
    given = _checked(payload)
    with transaction.atomic():
        held(request, workspace)
        try:
            sites_api.hold(workspace.id, site_id)
        except HttpError:
            raise HttpError(404, NO_SITE) from None
        reports = SiteReport.objects.in_workspace(workspace).filter(site_id=site_id)
        # Held, so it can't be deleted before the link to it is saved.
        reports = reports.select_for_update(no_key=True)
        report = reports.filter(id=payload.report_id).first() if payload.report_id else None
        if payload.report_id and report is None:
            raise HttpError(404, NO_REPORT)
        link = SiteLink(workspace=workspace, site_id=site_id, created_by=request.user, report=report, **given)
        link.lock_with(payload.password or "")
        link.save()
        if payload.email:
            emails.put(link, payload.email, new=True)
        return Status(201, _out(link))


@router.put("/site-links/{site_link_id}", response=SiteLinkOut)
def change_link(request: HttpRequest, site_link_id: UUID, payload: SiteLinkIn):
    """Its address stays, so whoever has it sees the change."""
    workspace = allowed(request, Action.MANAGE).workspace
    given = _checked(payload)
    with transaction.atomic():
        held(request, workspace)
        link = _links(workspace).select_for_update(of=("self",)).filter(id=site_link_id).first()
        if link is None or link.revoked:
            raise HttpError(404, NO_LINK)
        if link.report_id != payload.report_id:
            raise HttpError(400, "A link stays to what it was made for. Make another.")
        for name, value in given.items():
            setattr(link, name, value)
        if payload.password is not None:
            link.lock_with(payload.password)
        link.save(update_fields=[*given, "password"])
        if "email" in payload.model_fields_set:
            emails.put(link, payload.email)
        return _out(_links(workspace).get(id=link.id))


@router.delete("/site-links/{site_link_id}", response={204: None})
def end_link(request: HttpRequest, site_link_id: UUID):
    workspace = allowed(request, Action.MANAGE).workspace
    with transaction.atomic():
        held(request, workspace)
        own = SiteLink.objects.in_workspace(workspace).filter(id=site_link_id, revoked__isnull=True)
        if not own.update(revoked=timezone.now()):
            raise HttpError(404, NO_LINK)
        LinkEmail.objects.in_workspace(workspace).filter(link_id=site_link_id).delete()
    return Status(204, None)


# --- whoever holds a link -----------------------------------------------------------------


class PeriodOut(Schema):
    start: date
    end: date


class DatesOut(Schema):
    """Every date there is, for a link that lets a visitor choose."""

    range: str
    compare: str
    spans: dict[str, PeriodOut]
    first: date
    last: date
    # Days between without any figures.
    empty: list[date]


class ScreenOut(Schema):
    id: str
    name: str
    kind: str


class ViewOut(Schema):
    # All there is to say before the password is given.
    locked: bool
    # Whether it is a link to a report, which `/report` has. Then nothing below is filled in.
    report: bool = False
    site: str = ""
    home: str = ""
    screens: list[ScreenOut] = []
    measures: list[str] = []
    type: str = ""
    country: str = ""
    device: str = ""
    # Without the text of what is left out.
    only: list[OnlyOut] = []
    period: PeriodOut | None = None
    before: PeriodOut | None = None
    dates: DatesOut | None = None
    mark: bool = True


class PasswordIn(Schema):
    password: str = Field(max_length=128)


@contextmanager
def telling() -> Iterator[None]:
    """For the people here, with the reason when Google's figures can't be had."""
    try:
        with query.answering():
            yield
    except query.Refused as e:
        raise HttpError(400, str(e)) from None


@contextmanager
def _answering() -> Iterator[None]:
    """Why Google's figures can't be had is for the people here, not for a visitor."""
    try:
        with query.answering():
            yield
    except query.Refused:
        raise HttpError(400, NOT_NOW) from None


def _shows(link: SiteLink) -> Shows:
    if (shows := kept(link.shows)) is None:
        raise HttpError(404, gate.GONE)
    return shows


def _view(link: SiteLink, asked: AskedIn):
    return view(link.workspace, link.site_id, _shows(link), asked.range, asked.compare)


@stopping.post("/stop-emails", response={204: None})
def stop_emails(request: HttpRequest, payload: StopIn):
    """For whoever got an email. A press of a button, as mail programs open links by themselves."""
    limits.miss(request)
    if not emails.stop(payload.token):
        raise HttpError(404, "That address doesn’t work. Copy all of it from the email.")
    return Status(204, None)


@visitors.get("/{token}", response=ViewOut)
def open_link(request: HttpRequest, token: str, asked: Query[AskedIn]):
    """What the link shows and for which dates. The figures are asked for screen by screen."""
    if not gate.is_open(request, gate.link_for(request, token, "read")):
        return {"locked": True}
    link = gate.opened(request, token)
    if link.report_id:
        return {"locked": False, "report": True}
    with _answering():
        seen = _view(link, asked)
    shows, dates = seen.shows, seen.dates
    periods = seen.asked.periods if seen.asked else []
    spans = [{"start": start, "end": end} for start, end in periods]
    return {
        "locked": False,
        "site": link.site.name,
        "home": link.site.home,
        "screens": [
            {"id": id_, "name": SCREENS[id_].name, "kind": SCREENS[id_].kind} for id_ in shown(shows)
        ],
        "measures": seen.measures,
        "type": shows.type,
        "country": two_letters(shows.country) or shows.country,
        "device": seen.asked.device if seen.asked else shows.device,
        "only": told(shows.only),
        "period": spans[0] if spans else None,
        "before": spans[1] if len(spans) > 1 else None,
        "dates": {
            "range": dates.range,
            "compare": dates.compare,
            "spans": {name: {"start": s, "end": e} for name, (s, e) in dates.spans.items()},
            "first": dates.first,
            "last": dates.last,
            "empty": seen.empty,
        }
        if dates and shows.choose_dates
        else None,
        "mark": shows.mark,
    }


@visitors.post("/{token}/unlock", response={204: None})
def unlock_link(request: HttpRequest, response: HttpResponse, token: str, payload: PasswordIn):
    gate.unlock(request, response, token, payload.password)
    return Status(204, None)


@visitors.get("/{token}/site-icons", response=sites_api.IconsOut)
def link_icons(request: HttpRequest, token: str):
    link = gate.opened(request, token, "icons")
    return icons.wanted(link.workspace, filter(None, [icons.host_of(link.site.home)]))


@visitors.get("/{token}/screens/{screen}", response=dict)
def open_screen(request: HttpRequest, token: str, screen: str, asked: Query[AskedIn]):
    link = gate.opened(request, token)
    shows = _shows(link)
    if screen not in shown(shows):
        raise HttpError(404, "This link doesn’t show that.")
    with _answering():
        seen = _view(link, asked)
        if seen.asked is None:
            raise HttpError(400, "There are no figures for these dates.")
        said = SCREENS[screen].answer(seen, asked)
    return SCREENS[screen].out(**said).model_dump(mode="json")


@visitors.get("/{token}/report", response=reports.SeenOut)
def open_report(request: HttpRequest, token: str):
    """Takes nothing from whoever opens it: a report says one thing to everyone."""
    link = gate.opened(request, token, "report")
    if link.report is None:
        raise HttpError(404, "This link doesn’t show that.")
    with _answering():
        said = reports.said(link.report)
    if said is None:
        raise HttpError(404, gate.GONE)
    return said
