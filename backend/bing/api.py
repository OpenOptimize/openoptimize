"""Bing keys, each site's Bing site and its import, for owners and admins. See
docs/decisions/0180."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth
from pydantic import Field

from accounts.access import Action
from accounts.api import allowed, refusal
from accounts.models import Workspace
from sites.models import Site

from . import client, keys, linking, state
from .models import BingKey, BingLink, BingSite

router = Router(auth=django_auth)

GONE = "That site no longer exists. Reload and try again."
NOT_READABLE = (
    "No key here can read that site at Bing, or Bing says it isn't verified. "
    "Check it in Bing Webmaster Tools."
)
KEY_REFUSED = "Bing refused that key. Copy it again from Settings → API access in Bing Webmaster Tools."
KEY_UNCHECKED = "Bing didn't answer, so the key couldn't be checked. Try again in a minute."
ALREADY = "This workspace has that key already."
TOO_MANY = "That is as many keys as a workspace can hold."
HISTORY_GONE = "There is nothing kept for that site any more. Close this and look again."
NOT_CONFIRMED = "Type the address exactly as it is shown. Nothing was deleted."
IN_USE = "A site uses this again, so nothing was deleted."


class KeyIn(Schema):
    name: str = Field("", max_length=80)
    key: str = Field(min_length=8, max_length=200)


class KeyOut(Schema):
    """Never the key itself."""

    id: UUID
    name: str
    added: datetime
    added_by: str
    problem: str


class SiteName(Schema):
    id: UUID
    name: str


class FoundOut(Schema):
    url: str
    key_id: UUID | None
    verified: bool
    sites: list[SiteName]
    # For one site's list: whether the address fits it.
    matches: bool = False
    # Its figures are kept here, so it can be chosen with no key listing it.
    kept: bool = False


class FoundList(Schema):
    sites: list[FoundOut]
    # What is wrong with a key that couldn't be asked: `refused` or `unreachable`, by its id.
    problems: dict[str, str]


class TotalsOut(Schema):
    days: int
    first: date
    last: date
    missing: int


class SearchesOut(Schema):
    dates: int
    first: date
    last: date
    grain: str


class ListOut(Schema):
    method: str
    rows: int
    error: str
    asked: datetime


class BingSiteOut(Schema):
    id: UUID
    url: str
    status: str
    error: str
    total: int
    done: int
    waiting_until: datetime | None
    imported_at: datetime | None
    asked: bool
    automatic: bool
    next_due: datetime | None
    # How many other sites use it, and so share that switch.
    shared: int
    # Whether Bing's figures take in pages outside this site's.
    covers_more: bool
    totals: TotalsOut | None
    searches: SearchesOut | None
    crawl_days: int
    linked_pages: int
    lists: list[ListOut]
    # Requests Bing wouldn't answer, so their figures are missing.
    skipped: int


class SiteBingOut(Schema):
    # Whether the workspace has any key.
    keys: bool
    # Whether there is history no site uses.
    kept: bool
    bing: BingSiteOut | None


class ChooseIn(Schema):
    # As Bing names it, or empty for none.
    url: str = Field("", max_length=2000)


class AutomaticIn(Schema):
    on: bool


class KeptOut(Schema):
    id: UUID
    url: str
    totals: TotalsOut | None
    imported_at: datetime | None


class EraseIn(Schema):
    name: str = Field(max_length=2000)


class WarningOut(Schema):
    site_id: UUID
    url: str
    message: str
    imported_at: datetime | None


def _manage(request: HttpRequest) -> Workspace:
    return allowed(request, Action.MANAGE).workspace


def _keys(workspace: Workspace) -> list[dict]:
    rows = BingKey.objects.in_workspace(workspace).select_related("added_by").order_by("added", "id")
    return [
        {
            "id": k.id,
            "name": k.name,
            "added": k.added,
            "added_by": (k.added_by.name or k.added_by.email) if k.added_by else "",
            "problem": k.problem,
        }
        for k in rows
    ]


@router.get("/bing/keys", response=list[KeyOut])
def list_keys(request: HttpRequest):
    return _keys(_manage(request))


@router.post("/bing/keys", response=list[KeyOut])
def add_key(request: HttpRequest, payload: KeyIn):
    """Check the key with Bing and keep it, sealed."""
    workspace = _manage(request)
    try:
        keys.add(workspace, request.user.pk, payload.name.strip(), payload.key.strip())
    except client.KeyRefused:
        raise HttpError(400, KEY_REFUSED) from None
    except client.BingError:
        raise HttpError(502, KEY_UNCHECKED) from None
    except keys.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except keys.Already:
        raise HttpError(409, ALREADY) from None
    except keys.TooMany:
        raise HttpError(409, TOO_MANY) from None
    return _keys(workspace)


@router.delete("/bing/keys/{key_id}", response=list[KeyOut])
def remove_key(request: HttpRequest, key_id: UUID):
    workspace = _manage(request)
    try:
        removed = keys.remove(workspace, request.user.pk, key_id)
    except keys.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    if not removed:
        raise HttpError(404, "Key not found")
    return _keys(workspace)


def _users(workspace: Workspace) -> dict[str, list[dict]]:
    """Which sites use each Bing site, by its address."""
    urls = dict(BingSite.objects.in_workspace(workspace).values_list("id", "url"))
    links = dict(BingLink.objects.in_workspace(workspace).values_list("site_id", "bing_site_id"))
    named = Site.objects.in_workspace(workspace).filter(id__in=links).order_by("name")
    found: dict[str, list[dict]] = {}
    for site in named:
        found.setdefault(urls[links[site.id]], []).append({"id": site.id, "name": site.name})
    return found


def _found(workspace: Workspace, scopes: list | None = None) -> dict:
    listed, problems = linking.available(workspace)
    held = {row.url for row in linking.kept(workspace)} if scopes is not None else set()
    users = _users(workspace)
    rows = [
        {"url": f.url, "key_id": f.key_id, "verified": f.verified, "sites": users.pop(f.url, [])}
        for f in listed
    ]
    # One a site uses that no key lists any more is still shown, so losing it never hides it.
    rows += [{"url": url, "key_id": None, "verified": False, "sites": s} for url, s in sorted(users.items())]
    rows = [{**row, "kept": row["url"] in held} for row in rows]
    shown = {row["url"] for row in rows}
    rows += [
        {"url": url, "key_id": None, "verified": False, "sites": [], "kept": True}
        for url in sorted(held - shown)
    ]
    if scopes is not None:
        score = {row["url"]: linking.match(row["url"], scopes) for row in rows}
        rows.sort(key=lambda row: (-score[row["url"]], row["url"]))
        rows = [{**row, "matches": score[row["url"]] > 0} for row in rows]
    return {"sites": rows, "problems": {str(key_id): why for key_id, why in problems.items()}}


@router.get("/bing/sites", response=FoundList)
def workspace_sites(request: HttpRequest):
    """The sites the workspace's keys can read, and which sites use each. Asks Bing."""
    return _found(_manage(request))


@router.get("/bing/linked", response=list[UUID])
def linked_sites(request: HttpRequest):
    """The sites that have a Bing site, whose settings stay reachable with every key removed."""
    return list(BingLink.objects.in_workspace(_manage(request)).values_list("site_id", flat=True))


def _site(workspace: Workspace, site_id: UUID) -> Site:
    try:
        return linking.site_of(workspace, site_id)
    except linking.Gone:
        raise HttpError(404, GONE) from None


def _out(workspace: Workspace, site_id: UUID) -> dict:
    site = _site(workspace, site_id)
    row = linking.linked(workspace, site.id)
    out: dict = {
        "keys": BingKey.objects.in_workspace(workspace).exists(),
        "kept": bool(linking.kept(workspace)),
        "bing": None,
    }
    if row is None:
        return out
    turned = state.switch(workspace, row.id)
    on = turned is not None and turned.on
    users = BingLink.objects.in_workspace(workspace).filter(bing_site=row).count()
    out["bing"] = {
        **{
            name: getattr(row, name)
            for name in ("id", "url", "status", "error", "total", "done", "waiting_until", "imported_at")
        },
        "asked": row.first_asked_at is not None,
        "automatic": on,
        "next_due": turned.due if turned is not None and on else None,
        "shared": users - 1,
        "covers_more": linking.covers_more(row.url, list(site.scopes.filter(workspace=workspace))),
        **state.of(workspace, row),
    }
    return out


def _change(request: HttpRequest, site_id: UUID, change, *args) -> dict:
    workspace = _manage(request)
    try:
        change(workspace, request.user.pk, site_id, *args)
    except linking.Gone:
        raise HttpError(404, GONE) from None
    except linking.NotReadable:
        raise HttpError(400, NOT_READABLE) from None
    except keys.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    return _out(workspace, site_id)


@router.get("/sites/{site_id}/bing", response=SiteBingOut)
def site_bing(request: HttpRequest, site_id: UUID):
    return _out(_manage(request), site_id)


@router.get("/sites/{site_id}/bing/available", response=FoundList)
def available(request: HttpRequest, site_id: UUID):
    """The sites the keys can read, those matching this site's address first. Asks Bing."""
    workspace = _manage(request)
    site = _site(workspace, site_id)
    return _found(workspace, list(site.scopes.filter(workspace=workspace)))


@router.put("/sites/{site_id}/bing", response=SiteBingOut)
def choose(request: HttpRequest, site_id: UUID, payload: ChooseIn):
    return _change(request, site_id, linking.choose, payload.url)


@router.post("/sites/{site_id}/bing/import", response=SiteBingOut)
def start_import(request: HttpRequest, site_id: UUID):
    return _change(request, site_id, linking.start)


@router.post("/sites/{site_id}/bing/stop", response=SiteBingOut)
def stop_import(request: HttpRequest, site_id: UUID):
    return _change(request, site_id, linking.stop)


@router.post("/sites/{site_id}/bing/automatic", response=SiteBingOut)
def set_automatic(request: HttpRequest, site_id: UUID, payload: AutomaticIn):
    return _change(request, site_id, linking.set_automatic, payload.on)


def _kept(workspace: Workspace) -> list[dict]:
    return [
        {
            "id": row.id,
            "url": row.url,
            "totals": state.totals(workspace, row.id),
            "imported_at": row.imported_at,
        }
        for row in linking.kept(workspace)
    ]


@router.get("/bing/kept", response=list[KeptOut])
def kept(request: HttpRequest):
    """What was imported for Bing sites no site uses any more."""
    return _kept(_manage(request))


@router.post("/bing/kept/{bing_site_id}/delete", response=list[KeptOut])
def erase(request: HttpRequest, bing_site_id: UUID, payload: EraseIn):
    workspace = _manage(request)
    try:
        linking.erase(workspace, request.user.pk, bing_site_id, payload.name)
    except keys.NotAllowed:
        raise HttpError(403, refusal(Action.MANAGE)) from None
    except linking.Gone:
        raise HttpError(404, HISTORY_GONE) from None
    except linking.InUse:
        raise HttpError(409, IN_USE) from None
    except linking.NotConfirmed:
        raise HttpError(400, NOT_CONFIRMED) from None
    return _kept(workspace)


@router.get("/bing/warnings", response=list[WarningOut])
def warnings(request: HttpRequest):
    """What is keeping figures from coming in, for each site it matters to."""
    workspace = _manage(request)
    rows = {r.id: r for r in BingSite.objects.in_workspace(workspace)}
    said = {i: state.warning(workspace, r) for i, r in rows.items()}
    links = BingLink.objects.in_workspace(workspace).order_by("bing_site_id", "site_id")
    return [
        {
            "site_id": site_id,
            "url": rows[bing_id].url,
            "message": said[bing_id],
            "imported_at": rows[bing_id].imported_at,
        }
        for site_id, bing_id in links.values_list("site_id", "bing_site_id")
        if said[bing_id]
    ]
