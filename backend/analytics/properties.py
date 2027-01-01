"""Which Google Analytics properties a site takes its figures from, and starting and stopping their
import. See docs/decisions/0141.

Locks: the workspace, the person's membership, the site, its `SiteAnalytics` rows, then the
properties in id order. Changes take turns with those to Search Console's properties
(`googledata.properties.take_turns`), so deleting a site has one turn to wait for.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Min, Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from alerts import runs as alerts
from briefs import jobs, schedules
from googledata import connections, google
from googledata.models import Connection
from googledata.properties import (
    BeingDeleted,
    Changed,
    Gone,
    NotConfirmed,
    NotReadable,
    _begin,
    _site,
    lists_of,
    still_allowed,
    take_turns,
    taken_over,
)
from sites.models import Site

from . import kinds, reports
from .models import AnalyticsGap, AnalyticsPart, AnalyticsProperty, NotFoundTitles, SiteAnalytics

__all__ = ["BeingDeleted", "Changed", "Gone", "NotConfirmed", "NotReadable"]

IMPORT_JOB = "import_analytics"
# What the checks for alerts know Google Analytics by (docs/decisions/0210).
SOURCE = "analytics"
# The schedule that has it come round, and what deletes the history of one.
CHECK_JOB = "check_analytics"
REMOVE_JOB = "remove_analytics"
Status = AnalyticsProperty.Status
BUSY = (Status.QUEUED, Status.IMPORTING, Status.WAITING)


# --- reading -----------------------------------------------------------------------------


def of_site(workspace, site_id) -> list[AnalyticsProperty]:
    links = SiteAnalytics.objects.in_workspace(workspace).filter(site_id=site_id)
    rows = AnalyticsProperty.objects.in_workspace(workspace).filter(id__in=links.values("property_id"))
    return list(rows.order_by("name", "number"))


def name_of(found: AnalyticsProperty) -> str:
    """What to call a property, and what to type to delete it: spaces as a page shows them."""
    return " ".join(found.name.split()) or found.number


def in_use(workspace) -> list[AnalyticsProperty]:
    links = SiteAnalytics.objects.in_workspace(workspace)
    rows = AnalyticsProperty.objects.in_workspace(workspace).filter(id__in=links.values("property_id"))
    return list(rows.order_by("name", "number"))


def users_of(workspace, ids) -> list[UUID]:
    """The sites that use any of these properties."""
    links = SiteAnalytics.objects.in_workspace(workspace).filter(property__in=ids)
    return sorted(set(links.values_list("site_id", flat=True)), key=str)


def user_counts(workspace, ids) -> dict[UUID, int]:
    """How many sites use each property."""
    links = SiteAnalytics.objects.in_workspace(workspace).filter(property_id__in=ids)
    return dict(links.values_list("property_id").annotate(n=Count("id")).order_by())


def history(workspace, ids) -> dict[UUID, dict]:
    """Per property with anything held: how many days, the first and the last, and how many kinds of
    them, which only ever grows. This is what deleting it would lose."""
    rows = AnalyticsPart.objects.in_workspace(workspace).filter(property_id__in=ids).values("property_id")
    rows = rows.annotate(
        days=Count("day", distinct=True), first=Min("day"), last=Max("day"), parts=Count("id")
    )
    return {row.pop("property_id"): row for row in rows.order_by()}


def kept(workspace) -> list[dict]:
    """The properties no site uses any more, and what is still held for each."""
    used = SiteAnalytics.objects.in_workspace(workspace).values("property_id")
    rows = AnalyticsProperty.objects.in_workspace(workspace).exclude(id__in=used).order_by("name", "number")
    rows = list(rows)
    held = history(workspace, [p.id for p in rows])
    return [
        {"id": p.id, "number": p.number, "name": name_of(p), "deleting": p.deleting is not None, **held[p.id]}
        for p in rows
        if p.id in held
    ]


def parts(workspace, found: list[AnalyticsProperty]) -> dict[UUID, list[dict]]:
    """Per property: how each kind of its figures stands, in the order they are asked for."""
    ids = [p.id for p in found]
    rows = (
        AnalyticsPart.objects.in_workspace(workspace)
        .filter(property_id__in=ids)
        .values("property_id", "kind")
    )
    rows = rows.annotate(
        days=Count("id"),
        first=Min("day"),
        last=Max("day"),
        sampled=Count("id", filter=Q(sampled=True)),
        held_back=Count("id", filter=Q(held_back=True)),
        rolled_up=Count("id", filter=Q(rolled_up=True)),
        revenue_hidden=Count("id", filter=Q(revenue_hidden=True)),
    )
    held: dict[UUID, dict[str, dict]] = defaultdict(dict)
    for row in rows.order_by():
        held[row.pop("property_id")][row["kind"]] = row
    why = {
        (g.property_id, g.kind): g.why
        for g in AnalyticsGap.objects.in_workspace(workspace).filter(
            property_id__in=ids, until__gt=timezone.now()
        )
    }
    counts = ("days", "sampled", "held_back", "rolled_up", "revenue_hidden")
    nothing = {"first": None, "last": None, **dict.fromkeys(counts, 0)}
    return {
        p.id: [
            {**nothing, "kind": str(kind), **held[p.id].get(kind, {}), "why": why.get((p.id, kind), "")}
            for kind in kinds.SPECS
        ]
        for p in found
    }


def available(workspace: Workspace, user_id, site_id) -> tuple[list[dict], list[dict]]:
    """The properties the connected accounts can read, by name, and what is wrong with each account
    that couldn't be asked. Asks Google. What is kept for a property no site uses is there too."""
    _site(workspace, site_id)
    asked, problems = _readable(workspace, user_id)
    rest = {p["number"]: p for p in kept(workspace) if not p["deleting"]}
    found = [
        {
            "number": one.number,
            "name": one.name,
            "in_account": one.account,
            "history": rest.pop(one.number, None),
        }
        for one, _row in asked.values()
    ]
    found += [{"number": n, "name": p["name"], "in_account": "", "history": p} for n, p in rest.items()]
    problems = _with_apis(workspace, user_id, problems)
    return sorted(found, key=lambda p: (p["name"].lower(), p["number"])), problems


def _readable(
    workspace: Workspace, user_id
) -> tuple[dict[str, tuple[reports.Listed, Connection]], list[dict]]:
    """Every property the connected accounts can read, with the first account that said so."""
    rows = connections.accounts(google.ANALYTICS, workspace)
    lists, problems = lists_of(workspace, rows, reports.properties)
    still_allowed(workspace, user_id)
    found: dict[str, tuple[reports.Listed, Connection]] = {}
    for row in rows:
        for one in lists.get(row.id, []):
            found.setdefault(one.number, (one, row))
    return found, problems


def _with_apis(workspace: Workspace, user_id, problems: list[dict]) -> list[dict]:
    """These problems, with which of the two APIs Analytics needs is off. The one that gives figures can
    be off while properties are listed, and every import then fails, so it is asked about either way.
    They belong to the install's own Google project, so one account answers for all."""
    off = {p["account"] for p in problems if p["problem"] == "api-off"}
    wrong = {p["account"] for p in problems}
    rows = connections.accounts(google.ANALYTICS, workspace)
    row = next((r for r in rows if (r.id in off if off else r.id not in wrong)), None)
    if row is None:
        return problems
    apis = _apis(workspace, row, listing=not off)
    still_allowed(workspace, user_id)
    if off:
        return [{**p, "apis": apis} if p["problem"] == "api-off" else p for p in problems]
    if apis[1]["on"] is False:
        return [*problems, {"account": row.id, "email": row.email, "problem": "api-off", "apis": apis}]
    return problems


def _apis(workspace: Workspace, row: Connection, listing: bool) -> list[dict]:
    """Both APIs, and whether each is on. `listing` is whether the one that lists properties is."""
    try:
        figures = reports.figures_api_on(connections.access_token(row, workspace))
    except google.GoogleError:
        figures = None
    # A client ID begins with the number of the project it is in.
    project = settings.GOOGLE_CLIENT_ID.split("-")[0]
    about = f"?project={project}" if project.isascii() and project.isdigit() else ""
    library = "https://console.cloud.google.com/apis/library"
    return [
        {
            "name": "Google Analytics Admin API",
            "about": "Lists your properties",
            "on": listing,
            "link": f"{library}/analyticsadmin.googleapis.com{about}",
        },
        {
            "name": "Google Analytics Data API",
            "about": "Gives their figures",
            "on": figures,
            "link": f"{library}/analyticsdata.googleapis.com{about}",
        },
    ]


def everywhere(workspace: Workspace, user_id) -> tuple[list[dict], list[dict]]:
    """Every property the connected accounts can read and every one a site uses, each with those
    sites. Asks Google."""
    asked, problems = _readable(workspace, user_id)
    rows = {
        one.number: {
            "number": one.number,
            "name": one.name,
            "in_account": one.account,
            "readable": True,
            "sites": [],
        }
        for one, _row in asked.values()
    }
    links = SiteAnalytics.objects.in_workspace(workspace).select_related("property", "site")
    for link in links.order_by("site__name", "site_id"):
        p = link.property
        none = {"number": p.number, "name": p.name, "in_account": "", "readable": False, "sites": []}
        rows.setdefault(p.number, none)["sites"].append({"id": link.site_id, "name": link.site.name})
    order = sorted(rows.values(), key=lambda p: (not p["sites"], p["name"].lower(), p["number"]))
    return order, _with_apis(workspace, user_id, problems)


def after(workspace: Workspace, user_id, row: Connection) -> list[dict]:
    """What becomes of each property read with this account once it is gone. Asks Google."""

    def read(token: str) -> list[str]:
        return [one.number for one in reports.properties(token)]

    return taken_over(
        workspace,
        user_id,
        row,
        [(p, p.number, p.name) for p in in_use(workspace)],
        read,
        last=lambda p, r: connections.revision(r) in p.blind,
    )


# --- changing ----------------------------------------------------------------------------


def _linked(workspace: Workspace, site: Site) -> dict:
    """The site's links, locked, by property."""
    rows = SiteAnalytics.objects.in_workspace(workspace).filter(site=site)
    return dict(rows.select_for_update().order_by("id").values_list("property_id", "id"))


def choose(workspace: Workspace, user_id, site_id, wanted: list[str], seen: list[UUID]) -> None:
    """Make these the site's properties, by number, in place of the ones the person saw, and start
    importing those never imported. One the site doesn't have yet has to be readable now by a
    connected account, unless its history was kept here: that is the workspace's already."""
    numbers = set(wanted)
    have = {p.number for p in of_site(workspace, _site(workspace, site_id).id)}
    here = {p["number"] for p in kept(workspace) if not p["deleting"]}
    asked: dict[str, tuple[reports.Listed, Connection]] = {}
    if new := numbers - have - here:
        found, _problems = _readable(workspace, user_id)
        if not new <= set(found):
            raise NotReadable
        asked = {number: found[number] for number in new}
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        linked = _linked(workspace, site)
        now = {p.number: p.id for p in of_site(workspace, site.id)}
        # Leaving one out stops its import, so never one someone else chose meanwhile. And one taken
        # as already the site's, so not checked with Google, has to be so still.
        if set(now.values()) != set(seen) or (numbers & have) - set(now):
            raise Changed
        rows = {
            p.number: p
            for p in AnalyticsProperty.objects.in_workspace(workspace)
            .select_for_update()
            .filter(Q(number__in=numbers) | Q(id__in=linked))
            .order_by("id")
        }
        # What Google said was about that grant, not one that has replaced it.
        for account in {row.id: row for _one, row in asked.values()}.values():
            current = connections.get(workspace, account.id)
            if current is None or connections.revision(current) != connections.revision(account):
                raise Changed
        for number in sorted(numbers):
            row = rows.get(number)
            if row is None:
                # Kept here when it was looked up, and deleted since.
                if number not in asked:
                    raise Changed
                one, account = asked[number]
                row = AnalyticsProperty.objects.create(
                    workspace=workspace, number=number, name=one.name, account=account.id
                )
            if row.deleting is not None:
                raise BeingDeleted
            if row.id not in linked:
                SiteAnalytics.objects.create(workspace=workspace, site=site, property=row)
                if row.status not in BUSY:
                    begin(workspace, row, user_id)
                schedules.add(workspace, CHECK_JOB, row.id)
        _unlink(
            workspace, [linked[p.id] for p in rows.values() if p.id in linked and p.number not in numbers]
        )
        if numbers != set(now):
            alerts.again(workspace, site.id, [SOURCE])


def _unlink(workspace: Workspace, link_ids: list) -> None:
    gone = SiteAnalytics._base_manager.filter(workspace_id=workspace.id, id__in=link_ids)
    ids = set(gone.values_list("property_id", flat=True))
    gone._raw_delete(gone.db)
    left = ids - set(user_counts(workspace, ids))
    rows = AnalyticsProperty.objects.in_workspace(workspace).select_for_update().filter(id__in=left)
    # Held before looking at what came in, as an import may be writing its first day.
    rows = list(rows.order_by("id"))
    held = history(workspace, left)
    # No site uses these any more, so nothing more is read for them, even before the job runs. What
    # was imported stays, for a site that uses it again or until someone deletes it by name.
    for row in rows:
        if row.id in held:
            if row.status in BUSY:
                _halt(workspace, [row.id])
            continue
        schedules.drop(workspace.id, CHECK_JOB, row.id)
        for model in (AnalyticsGap, AnalyticsProperty):
            which = {"id": row.id} if model is AnalyticsProperty else {"property_id": row.id}
            empty = model._base_manager.filter(workspace_id=workspace.id, **which)
            empty._raw_delete(empty.db)


def leave(workspace: Workspace, site: Site) -> None:
    """Take a site that is being deleted off its properties. The caller holds the site, and took its
    turn (`take_turns`) before that."""
    words = NotFoundTitles.objects.in_workspace(workspace).filter(site=site)
    words._raw_delete(words.db)
    _unlink(workspace, list(_linked(workspace, site).values()))


def start(workspace: Workspace, user_id, site_id) -> None:
    """Import the site's properties. One already importing is left to continue, unless that is an
    automatic import: this one takes over."""
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        for row in _lock_properties(workspace, site):
            if row.status in BUSY and not row.by_itself:
                continue
            # Someone is asking, so what Google wouldn't give before is asked for again.
            gaps = AnalyticsGap.objects.in_workspace(workspace).filter(property_id=row.id)
            gaps._raw_delete(gaps.db)
            begin(workspace, row, user_id)
            schedules.add(workspace, CHECK_JOB, row.id)


def begin(workspace: Workspace, row: AnalyticsProperty, user_id) -> None:
    """Queue an import of a property the caller holds, for the person who asked or, for nobody, as
    the automatic one."""
    run, now = uuid.uuid4(), timezone.now()
    # What stopped the last automatic one is still so, for all anyone knows, until Google answers.
    asked = {} if user_id is None else {"error": ""}
    AnalyticsProperty.objects.in_workspace(workspace).filter(id=row.id).update(
        status=Status.QUEUED,
        run=run,
        by_itself=user_id is None,
        first_asked_at=row.first_asked_at or now,
        days_total=0,
        days_done=0,
        pauses=0,
        misses=0,
        waiting_until=None,
        **asked,
    )
    payload = {"property_id": str(row.id), "run": str(run), "began": now.isoformat()}
    if user_id is not None:
        payload["requested_by"] = str(user_id)
    jobs.enqueue(workspace, IMPORT_JOB, payload)


def set_automatic(workspace: Workspace, user_id, site_id, property_id: UUID, on: bool) -> None:
    """Have one of the site's properties read again by itself, or no more. The switch is the
    property's, so it changes for every site that uses it."""
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        row = next((p for p in _lock_properties(workspace, site) if p.id == property_id), None)
        if row is None:
            raise Changed
        schedules.switch(workspace, CHECK_JOB, row.id, on)
        if not on and row.by_itself and row.status in BUSY:
            _halt(workspace, [row.id])
        # Nothing else would look at them again, now that no import comes round by itself.
        alerts.queue(workspace, users_of(workspace.id, [row.id]), SOURCE, brought=False)


def erase(workspace: Workspace, user_id, property_id: UUID, name: str, seen: dict) -> None:
    """Delete everything held for a property no site uses, for someone who typed its name and was
    shown what that is (`seen`, as `history` gives it)."""
    with transaction.atomic():
        if not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
            raise connections.NotAllowed
        take_turns(workspace.id)
        rows = AnalyticsProperty.objects.in_workspace(workspace)
        row = rows.select_for_update().filter(id=property_id).first()
        if row is None:
            raise Gone
        if user_counts(workspace, [row.id]):
            raise Changed
        if row.deleting is not None:
            return
        if history(workspace, [row.id]).get(row.id) != seen:
            raise Changed
        if " ".join(name.split()) != name_of(row):
            raise NotConfirmed
        rows.filter(id=row.id).update(deleting=timezone.now())
        jobs.enqueue(workspace, REMOVE_JOB, {"property_id": str(row.id)})


def stop(workspace: Workspace, user_id, site_id) -> None:
    """Stop the site's imports. Every day already finished stays."""
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        _halt(workspace, [row.id for row in _lock_properties(workspace, site) if row.status in BUSY])


def _halt(workspace: Workspace, ids: list) -> None:
    AnalyticsProperty.objects.in_workspace(workspace).filter(id__in=ids).update(
        status=Status.STOPPED, run=None, waiting_until=None
    )


def _lock_properties(workspace: Workspace, site: Site) -> list[AnalyticsProperty]:
    rows = AnalyticsProperty.objects.in_workspace(workspace).select_for_update()
    return list(rows.filter(id__in=list(_linked(workspace, site))).order_by("id"))
