"""When a page went live, or was changed there, from this app. See docs/decisions/0170.

Worked out from the history of sends rather than written down as each one ends, so sends from before
this existed are marked too, and nothing here can stop one."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from itertools import groupby
from uuid import UUID

from django.db.models import QuerySet
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from accounts.models import Workspace
from googledata.properties import GOOGLE_ZONE
from publishing.models import PublishAttempt
from publishing.send import LIVE, SCHEDULED
from sites import addresses
from sites.finding import Rules
from sites.models import SiteScope

from .marks import Asked, Mark

PUBLISHED, UPDATED = "Published", "Updated"
CREATE = PublishAttempt.Action.CREATE


def google_day(at: datetime) -> date:
    """The day Google counts a moment in, so a mark is on the day its figures are for."""
    return at.astimezone(GOOGLE_ZONE).date()


def marks(asked: Asked) -> list[Mark]:
    own = PublishAttempt.objects.in_workspace(asked.workspace)
    scopes = SiteScope.objects.in_workspace(asked.workspace).filter(site=asked.site)
    site = Rules(list(scopes), [], [], {})
    rows = own.filter(finished__isnull=False, error="", asked="", post_id__isnull=False)
    if asked.last is not None:
        # A day later than any zone can put it.
        rows = rows.filter(finished__lt=datetime.combine(asked.last + timedelta(days=2), time.min, UTC))
    found = []
    for post_id, sends in _by_post(own, rows):
        for row, at, new in sends:
            day = google_day(at)
            address = _in_site(_address(row, post_id), site)
            if address is None or not asked.covers(day, day):
                continue
            found.append(
                Mark(
                    kind="send",
                    id=str(row["id"]),
                    start=day,
                    end=day,
                    title=PUBLISHED if new else UPDATED,
                    pages={address[0]: address[1]},
                    at=at,
                    by=row["user__name"] or row["user__email"] or "",
                    brief=row["publication__brief_id"],
                )
            )
    return found


def details(workspace: Workspace, found: list[Mark]) -> None:
    """The content score and the draft's revision of each."""
    own = PublishAttempt.objects.in_workspace(workspace).filter(id__in=[mark.id for mark in found])
    more = {
        str(id_): {"score": score, "revision": revision}
        for id_, score, revision in own.values_list("id", "sent__score", "sent__revision")
    }
    for mark in found:
        mark.more = more.get(mark.id, {})


def seen(workspace: Workspace, publication_id: UUID, post_id: int) -> list[tuple[dict, datetime, bool]]:
    """Each send of a post that readers saw, when they first did, and whether it was new to them."""
    own = PublishAttempt.objects.in_workspace(workspace)
    rows = own.filter(
        publication_id=publication_id, post_id=post_id, finished__isnull=False, error="", asked=""
    )
    return [one for _, sends in _by_post(own, rows) for one in sends]


def _by_post(own: QuerySet, rows: QuerySet) -> Iterator[tuple[int, list[tuple[dict, datetime, bool]]]]:
    # All of each post's sends, as whether it was there already is told by those before.
    said = list(
        rows.order_by("publication_id", "post_id", "finished", "id").values(
            "id",
            "post_id",
            "publication_id",
            "publication__brief_id",
            "publication__post_id",
            "publication__post_link",
            "publication__post_date",
            "finished",
            "post_status",
            "post_link",
            "post_was",
            "post_due",
            "post_address",
            "action",
            "user__name",
            "user__email",
        )
    )
    # Read apart: what was sent holds the whole post, and most rows aren't asked about.
    older = [r["id"] for r in said if r["post_status"] == SCHEDULED and r["post_due"] is None]
    asked_for = dict(own.filter(id__in=older).values_list("id", "sent__date_gmt"))
    for (_, post_id), sends in groupby(said, key=lambda r: (r["publication_id"], r["post_id"])):
        yield post_id, list(_went_live(list(sends), post_id, asked_for))


def _went_live(sends: list[dict], post_id: int, asked_for: dict) -> Iterator[tuple[dict, datetime, bool]]:
    """Each of a post's sends that readers saw, when they first did, and whether it was new to them.
    Not one left a draft, one scheduled and sent again before its time, or one still to come."""
    waiting, due = False, None
    for n, row in enumerate(sends):
        if row["post_status"] == LIVE:
            # Sends from before `post_was` was kept go by what this app had done to it.
            new = row["post_was"] != LIVE if row["post_was"] else waiting or row["action"] == CREATE
            waiting = False
            yield row, row["finished"], new
            continue
        waiting = True
        if row["post_status"] != SCHEDULED:
            due = None
            continue
        # One already scheduled keeps its time when a send doesn't give another.
        due = row["post_due"] or _moment(asked_for.get(row["id"])) or due
        if due is None and row["publication__post_id"] == post_id:
            due = row["publication__post_date"]
        later = sends[n + 1]["finished"] if n + 1 < len(sends) else None
        if due is None or due > timezone.now() or (later is not None and later <= due):
            continue
        waiting = False
        yield row, max(due, row["finished"]), True


def _address(row: dict, post_id: int) -> str:
    """Where readers find it. A scheduled post's own link has only its number (`/?p=14`), so for a send
    from before `post_address` was kept, the link WordPress gave since is used."""
    if row["post_status"] != SCHEDULED:
        return row["post_link"]
    if row["post_address"]:
        return row["post_address"]
    since = row["publication__post_link"] if row["publication__post_id"] == post_id else ""
    return since or row["post_link"]


def _moment(said: str | None) -> datetime | None:
    found = parse_datetime(said) if said else None
    # WordPress's `date_gmt` names no zone.
    return found.replace(tzinfo=found.tzinfo or timezone.get_default_timezone()) if found else None


def _in_site(link: str, site: Rules) -> tuple[str, str] | None:
    """The address by key, if it is the site's. A test copy sent to beside it is somewhere else."""
    try:
        address = addresses.page_address(link)
    except addresses.Refused:
        return None
    key, host, path = addresses.page_key(address)
    return (key, address) if site.in_scope(host, path) else None
