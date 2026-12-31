"""When a page went live, or was changed there, from this app. See docs/decisions/0170.

Worked out from the history of sends rather than written down as each one ends, so sends from before
this existed are marked too, and nothing here can stop one."""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime

from googledata.properties import GOOGLE_ZONE
from publishing.models import PublishAttempt
from publishing.send import LIVE, SCHEDULED
from sites import addresses
from sites.finding import Rules
from sites.models import SiteScope

from .marks import Asked, Mark

PUBLISHED, UPDATED = "Published", "Updated"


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
        rows = rows.filter(finished__lt=asked.last + timedelta(days=2))
    # All of each post's sends, as whether it was there already is told by those before.
    said = list(
        rows.order_by("publication_id", "finished", "id").values(
            "id",
            "publication_id",
            "publication__brief_id",
            "finished",
            "post_status",
            "post_link",
            "action",
            "user__name",
            "user__email",
        )
    )
    # Read apart: what was sent holds the whole post, and most rows aren't asked about.
    due = dict(
        own.filter(id__in=[r["id"] for r in said if r["post_status"] == SCHEDULED]).values_list(
            "id", "sent__date_gmt"
        )
    )
    found = []
    waiting: set = set()
    for n, row in enumerate(said):
        then = said[n + 1] if n + 1 < len(said) else None
        later = then["finished"] if then and then["publication_id"] == row["publication_id"] else None
        at = _went_live(row, _moment(due.get(row["id"])), later)
        if at is None:
            waiting.add(row["publication_id"])
            continue
        new = row["action"] == PublishAttempt.Action.CREATE or row["publication_id"] in waiting
        new = new or row["post_status"] == SCHEDULED
        waiting.discard(row["publication_id"])
        day = google_day(at)
        address = _in_site(row["post_link"], site)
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
    sent = own.filter(id__in=[mark.id for mark in found]).values_list("id", "sent__score", "sent__revision")
    more = {str(id_): {"score": score, "revision": revision} for id_, score, revision in sent}
    for mark in found:
        mark.more = more[mark.id]
    return found


def _went_live(row: dict, due: datetime | None, later: datetime | None) -> datetime | None:
    """When readers first saw what was sent. None if they never did: it was left a draft, or a
    scheduled one was sent again, or is still to come."""
    if row["post_status"] == LIVE:
        return row["finished"]
    if row["post_status"] != SCHEDULED:
        return None
    if due is None or due > timezone.now() or (later is not None and later <= due):
        return None
    return max(due, row["finished"])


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
