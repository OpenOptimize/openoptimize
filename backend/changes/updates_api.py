"""What each of Google's updates did to a site's clicks. See docs/decisions/0171.

Search Console figures, so for owners and admins, as the Search Console screen is."""

from __future__ import annotations

from datetime import date, datetime
from uuid import UUID

from django.conf import settings
from django.http import HttpRequest
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja.security import django_auth

from accounts.access import Action
from accounts.api import allowed
from googledata import query, sitepages
from googledata.models import Source
from sites import api as sites_api
from sites.models import Site

from . import compare, updates
from .models import UpdateFeed

router = Router(auth=django_auth)


class WeeksOut(Schema):
    start: date
    end: date


class OrdinaryOut(Schema):
    """What the site's clicks do between such weeks at every other time, a little widened."""

    low: float
    high: float
    count: int


class EffectOut(Schema):
    id: str
    name: str
    link: str
    announced: date | None
    start: date | None
    end: date | None
    # The kind of search the clicks are from: `web`, or `discover` for an update to Discover.
    source: str
    # `announced`, `running`, or one of `compare.Effect`.
    state: str
    # For one too early to say: the last day needed.
    ready: date | None
    before: WeeksOut | None
    after: WeeksOut | None
    clicks_before: int | None
    clicks_after: int | None
    # As a part of the clicks before: -0.1 is a tenth fewer.
    change: float | None
    ordinary: OrdinaryOut | None
    # Other updates in the same weeks, which can't be told apart from this one.
    also: list[str]


class UpdatesOut(Schema):
    updates: list[EffectOut]
    # When Google's list was last read. None when it never has been, or the install doesn't.
    read: datetime | None
    failed: bool
    # False when the install has it turned off, so the list may stop short of today.
    on: bool


def clicks_by_day(workspace, site_id: UUID, source: Source, first: date, last: date) -> dict[date, int]:
    """Each day known for the whole site, with 0 on one Google had nothing for."""
    question = query.Question(source=source, start=first, end=last)
    try:
        said = query.ask(workspace, site_id, question)
        rows = query.rows_of(workspace, site_id, question)
    except query.Refused as e:
        if str(e) == query.TOO_LONG:
            raise  # Not the same as having no figures.
        return {}
    days = said["days"]
    unknown = {*days["missing"], *days["never_imported"]}
    found = dict.fromkeys(sitepages.days_in([(first, last)]) - unknown, 0)
    for row in query.summed(rows, [(date.min, date.max)], "day"):
        if row["day"] in found:
            found[row["day"]] = row["clicks_0"]
    return found


def effects(workspace, site_id: UUID) -> list[dict]:
    listed = updates.of_site(workspace, site_id)
    stand = sitepages.standing(workspace, site_id)
    clicks: dict[Source, dict[date, int]] = {}
    said = []
    for update in listed:
        source = Source.DISCOVER if update.discover else Source.WEB
        effect = compare.Effect("announced" if update.start is None else "running")
        ready = None
        if update.start and update.end:
            if stand.first is None or stand.last is None:
                effect = compare.Effect("missing")
            else:
                if source not in clicks:
                    clicks[source] = clicks_by_day(workspace, site_id, source, stand.first, stand.last)
                effect = compare.judge(clicks[source], update.start, update.end, stand.last)
            if effect.state == "early":
                ready = update.end + compare.WEEK * compare.WEEKS
        around = effect.windows
        said.append(
            {
                "id": update.id,
                "name": update.name,
                "link": f"https://status.search.google.com/incidents/{update.id}",
                "announced": update.announced,
                "start": update.start,
                "end": update.end,
                "source": source.value,
                "state": effect.state,
                "ready": ready,
                "before": around and {"start": around.before[0], "end": around.before[1]},
                "after": around and {"start": around.after[0], "end": around.after[1]},
                "clicks_before": effect.before,
                "clicks_after": effect.after,
                "change": effect.change,
                "ordinary": effect.ordinary and vars(effect.ordinary),
                "also": _beside(update, listed, around),
            }
        )
    return said


def _beside(
    update: updates.Update, listed: list[updates.Update], around: compare.Windows | None
) -> list[str]:
    if around is None:
        return []
    first, last = around.before[0], around.after[1]
    return [
        u.name
        for u in listed
        if u.id != update.id and u.start and u.start <= last and (u.end is None or u.end >= first)
    ]


@router.get("/sites/{site_id}/search-updates", response=UpdatesOut)
def list_search_updates(request: HttpRequest, site_id: UUID):
    """Google's updates since the site's figures begin, the newest first, and what each did to clicks."""
    workspace = allowed(request, Action.MANAGE).workspace
    if not Site.objects.in_workspace(workspace).filter(id=site_id).exists():
        raise HttpError(404, sites_api.GONE)
    feed = UpdateFeed.objects.filter(id=1).first()
    try:
        with query.answering():
            found = effects(workspace, site_id)
    except query.Refused as e:
        raise HttpError(400, str(e)) from None
    return {
        "updates": found,
        "read": feed and feed.read,
        "failed": bool(feed and feed.failed),
        "on": settings.SEARCH_UPDATES,
    }
