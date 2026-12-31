"""Which Bing site each site takes its figures from, and starting and stopping its import. See
docs/decisions/0180.

Locks: the workspace, the person's membership, the site, its `BingLink`, then `BingSite` rows.
A job is only ever added here, never locked. No request to Bing is made inside a transaction.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from urllib.parse import urlsplit

from django.db import transaction

from accounts.models import Workspace
from alerts import runs as alerts
from briefs import schedules
from sites.models import Site, SiteScope

from . import checks, client, keys
from .importing import BUSY, IMPORT_JOB, Status, queue
from .models import FIGURES, Answer, BingKey, BingLink, BingSite, Skipped

log = logging.getLogger(__name__)


class Gone(Exception):
    """The site, or what was to be deleted, no longer exists."""


class NotReadable(Exception):
    """The key can't read that site, or Bing says it isn't verified."""


class NotConfirmed(Exception):
    """The name wasn't typed as shown."""


class InUse(Exception):
    """A site still takes its figures from it."""


@dataclass(frozen=True)
class Found:
    url: str
    key_id: uuid.UUID
    verified: bool


def available(workspace: Workspace) -> tuple[list[Found], dict[uuid.UUID, str]]:
    """Every site the workspace's keys can read, asked of Bing each time, and what is wrong with
    each key that couldn't be asked: `refused` or `unreachable`."""
    found: dict[str, Found] = {}
    problems: dict[uuid.UUID, str] = {}
    for row in BingKey.objects.in_workspace(workspace).order_by("added", "id"):
        value = keys.value(row)
        try:
            if value is None:
                raise client.KeyRefused
            sites = client.user_sites(value)
        except client.KeyRefused:
            keys.mark_refused(workspace.id, row.id)
            problems[row.id] = "refused"
            continue
        except client.BingError:
            problems[row.id] = "unreachable"
            continue
        BingKey.objects.in_workspace(workspace).filter(id=row.id).update(problem="")
        for site in sites:
            held = found.get(site.url)
            if held is None or (site.verified and not held.verified):
                found[site.url] = Found(site.url, row.id, site.verified)
    return sorted(found.values(), key=lambda f: f.url), problems


def _bare(host: str) -> str:
    return host.lower().removeprefix("www.")


def match(url: str, scopes: list[SiteScope]) -> int:
    """How well Bing's address fits a site's: 0 not at all. For putting the likely one first,
    never for deciding what counts."""
    parts = urlsplit(url if "://" in url else f"http://{url}")
    host, path = (parts.hostname or "").lower(), parts.path or "/"
    best = 0
    for scope in scopes:
        if scope.kind != SiteScope.Kind.INCLUDE or _bare(scope.host) != _bare(host):
            continue
        if not (path.startswith(scope.path) or scope.path.startswith(path)):
            continue
        score = 1 + 4 * (scope.host == host) + 2 * (scope.path.rstrip("/") == path.rstrip("/"))
        score += parts.scheme == "https"
        best = max(best, score)
    return best


def covers_more(url: str, scopes: list[SiteScope]) -> bool:
    """Whether Bing's figures for its site take in pages outside this site's."""
    path = urlsplit(url).path.rstrip("/")
    includes = [s for s in scopes if s.kind == SiteScope.Kind.INCLUDE]
    excluded = any(s.kind == SiteScope.Kind.EXCLUDE for s in scopes)
    return excluded or not any(s.path.rstrip("/") == path or s.path == "/" and not path for s in includes)


def site_of(workspace, site_id) -> Site:
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise Gone
    return site


def linked(workspace, site_id) -> BingSite | None:
    links = BingLink.objects.in_workspace(workspace).filter(site_id=site_id)
    return BingSite.objects.in_workspace(workspace).filter(id__in=links.values("bing_site_id")).first()


def _begin(workspace: Workspace, user_id, site_id) -> Site:
    keys.require_manager(workspace, user_id)
    site = Site.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=site_id).first()
    if site is None:
        raise Gone
    return site


def _locked(workspace: Workspace, site: Site) -> BingSite | None:
    links = BingLink.objects.in_workspace(workspace).select_for_update().filter(site=site)
    ids = list(links.values_list("bing_site_id", flat=True))
    return BingSite.objects.in_workspace(workspace).select_for_update().filter(id__in=ids).first()


def holds_figures(workspace, bing_site_id) -> bool:
    return any(
        m.objects.in_workspace(workspace).filter(bing_site_id=bing_site_id).exists()
        for m in FIGURES
        if m not in (Answer, Skipped)
    )


def _let_go(workspace: Workspace, row: BingSite) -> None:
    """A Bing site no site uses any more: its import stops, and what was imported is kept."""
    if BingLink.objects.in_workspace(workspace).filter(bing_site_id=row.id).exists():
        return
    mine = BingSite.objects.in_workspace(workspace).filter(id=row.id)
    if not holds_figures(workspace, row.id):
        schedules.drop(workspace.id, IMPORT_JOB, row.id)
        mine.delete()
    elif row.status in BUSY:
        mine.update(status=Status.STOPPED, run=None, waiting_until=None)


def leave(workspace: Workspace, site: Site) -> None:
    """A site is being deleted, under the caller's locks. What was imported is kept."""
    row = _locked(workspace, site)
    if row is None:
        return
    BingLink.objects.in_workspace(workspace).filter(site=site).delete()
    _let_go(workspace, row)


def choose(workspace: Workspace, user_id, site_id, url: str) -> None:
    """Make this the Bing site of a site, or with no address, take it off. One not used yet has
    to be readable now, unless its figures were kept here: those are the workspace's already."""
    site_of(workspace, site_id)
    key_id = None
    kept_already = url and BingSite.objects.in_workspace(workspace).filter(url=url).exists()
    if url and not kept_already:
        found, _problems = available(workspace)
        match_ = next((f for f in found if f.url == url and f.verified), None)
        if match_ is None:
            raise NotReadable
        key_id = match_.key_id
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        before = _locked(workspace, site)
        if before is not None and before.url == url:
            return
        BingLink.objects.in_workspace(workspace).filter(site=site).delete()
        if url:
            row, _made = (
                BingSite.objects.in_workspace(workspace)
                .select_for_update()
                .get_or_create(url=url, defaults={"workspace": workspace, "key_id": key_id})
            )
            BingLink.objects.create(workspace=workspace, site=site, bing_site=row)
        if before is not None:
            _let_go(workspace, before)
        # Last: the site takes other figures now, or none, so the checks answer anew.
        alerts.again(workspace, site.id, [checks.SOURCE])


def start(workspace: Workspace, user_id, site_id) -> None:
    """Import all Bing holds now, and new figures from then on."""
    with transaction.atomic():
        row = _locked(workspace, _begin(workspace, user_id, site_id))
        if row is None:
            raise Gone
        if row.status in BUSY and row.status != Status.WAITING:
            return
        queue(workspace, row.id, user_id)
        schedules.add(workspace, IMPORT_JOB, row.id)


def stop(workspace: Workspace, user_id, site_id) -> None:
    with transaction.atomic():
        row = _locked(workspace, _begin(workspace, user_id, site_id))
        if row is not None and row.status in BUSY:
            BingSite.objects.in_workspace(workspace).filter(id=row.id).update(
                status=Status.STOPPED, run=None, waiting_until=None
            )


def set_automatic(workspace: Workspace, user_id, site_id, on: bool) -> None:
    with transaction.atomic():
        row = _locked(workspace, _begin(workspace, user_id, site_id))
        # Nothing comes by itself before someone has asked for a first import.
        if row is None or row.first_asked_at is None:
            raise Gone
        schedules.switch(workspace, IMPORT_JOB, row.id, on)
        if not on:
            # With nothing coming by itself, "figures have stopped" may no longer be so. Switching
            # on looks at nothing: the first import is still to come, and would be called late.
            sites = BingLink.objects.in_workspace(workspace).filter(bing_site=row)
            alerts.queue(workspace, sites.values_list("site_id", flat=True), checks.SOURCE, brought=False)


def kept(workspace) -> list[BingSite]:
    """What was imported for Bing sites no site uses."""
    used = BingLink.objects.in_workspace(workspace).values("bing_site_id")
    return list(BingSite.objects.in_workspace(workspace).exclude(id__in=used).order_by("url"))


def erase(workspace: Workspace, user_id, bing_site_id, name: str) -> None:
    """Delete the history of a Bing site no site uses, for good."""
    with transaction.atomic():
        keys.require_manager(workspace, user_id)
        row = BingSite.objects.in_workspace(workspace).select_for_update().filter(id=bing_site_id).first()
        if row is None:
            raise Gone
        if BingLink.objects.in_workspace(workspace).filter(bing_site=row).exists():
            raise InUse
        if name != row.url:
            raise NotConfirmed
        for model in FIGURES:
            found = model.objects.in_workspace(workspace).filter(bing_site=row)
            found._raw_delete(found.db)
        schedules.drop(workspace.id, IMPORT_JOB, row.id)
        BingSite.objects.in_workspace(workspace).filter(id=row.id).delete()
