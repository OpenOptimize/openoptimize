"""The weekly summary of a site, or of all of them. See docs/decisions/0215. `tell` sends it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from accounts.models import Workspace
from googledata import digest as figures
from googledata import query
from publishing.models import Publication, PublishAttempt
from sites.models import Site

from . import reading, registry, wording
from .models import Alert, Destination
from .wording import Line, Message, Part, one_line

WEEK = timedelta(days=7)
# How many of each thing are named: more for one site than for each of several.
NAMED, NAMED_EACH = 5, 3
# Sites written out in one message. The rest are counted, and all of them are in the app.
SITES = 40
# Figures come in two or three days late. Any later and the last week isn't this one.
FRESH = timedelta(days=7)
DUE = "Was due to go live"


@dataclass(frozen=True)
class Post:
    label: str
    title: str
    link: str


@dataclass(frozen=True)
class SiteWeek:
    site: Site
    # The newest day of figures, and the week up to it. Neither without figures.
    day: date | None
    week: figures.Week | None
    # Why there is no week, when there are figures.
    why: str
    alerts: list[Alert]
    posts: list[Post]

    @property
    def empty(self) -> bool:
        return self.day is None and not self.alerts and not self.posts


def gather(workspace: Workspace, site: Site, now: datetime) -> SiteWeek:
    day, week, why = None, None, ""
    try:
        day = figures.last_day(workspace, site)
    except registry.CannotSay as e:
        # Such as a first import that is still running. The other sites have a week all the same.
        why = str(e)
    if day is not None and now.date() - day > FRESH:
        why = f"No new figures since {_day(day)}."
    elif day is not None:
        try:
            week = figures.week(workspace, site, day)
        except query.Refused as e:
            why = str(e)
    alerts = reading.of_status(
        Alert.objects.in_workspace(workspace).filter(site=site, over=None), Alert.Status.OPEN
    )
    order = list(reading.ordered(alerts.defer("items", "series", "members", "left"), Alert.Status.OPEN))
    return SiteWeek(site, day, week, why, order, posts(workspace, site, now))


def posts(workspace: Workspace, site: Site, now: datetime) -> list[Post]:
    """What OpenOptimize put on the website in the last seven days, and what was due to go live."""
    since = now - WEEK
    sends = PublishAttempt.objects.in_workspace(workspace).filter(
        connection__site=site, finished__isnull=False, error="", asked="", post_id__isnull=False
    )
    found: dict = {}
    recent = sends.filter(finished__gt=since, finished__lte=now, post_status__in=("publish", "future"))
    for sent in recent.select_related("publication__brief").order_by("finished", "id"):
        found[sent.publication_id] = sent
    before = sends.filter(publication__in=list(found))
    # By post, as a draft can be sent to a new one in place of the old.
    of = ("publication_id", "post_id")
    live = set(before.filter(finished__lte=since, post_status="publish").values_list(*of))
    scheduled = set(before.filter(post_status="future").values_list(*of))
    said = []
    for sent in found.values():
        label = _label(sent, live, scheduled, now)
        if not label:
            continue
        title = sent.sent.get("title") if isinstance(sent.sent, dict) else ""
        said.append(Post(label, one_line(str(title or sent.publication.brief.keyword)), sent.post_link))
    due = Publication.objects.in_workspace(workspace).filter(
        connection__site=site, post_status="future", post_date__gt=since, post_date__lte=now
    )
    for post in due.exclude(id__in=list(found)).select_related("brief").order_by("post_date", "id"):
        title = post.brief.title or post.brief.keyword
        said.append(Post(DUE, one_line(title), post.post_link or ""))
    return said


def _label(sent: PublishAttempt, live: set, scheduled: set, now: datetime) -> str:
    """What is known of a post, or nothing when it was scheduled and then taken back."""
    post, this = sent.publication, (sent.publication_id, sent.post_id)
    if sent.post_status == "future":
        # A later send that stopped to ask can have seen what became of it.
        if post.post_status == "publish":
            return "Published or updated" if this in live else "Published"
        if post.post_status not in ("future", None):
            return ""
        return DUE if post.post_date and post.post_date <= now else "Scheduled"
    if this in live:
        return "Updated"
    # Nothing here says whether one that was linked or scheduled had gone live by then.
    return "Published or updated" if post.linked or this in scheduled else "Published"


def message(
    to: Destination, sites: list[Site], base: str, now: datetime, alive: Callable[[], None]
) -> Message | None:
    """The summary, or None when there is nothing to sum up. `alive` is called before each site's figures,
    which can take a while."""
    each = []
    for site in sites:
        alive()
        each.append(gather(to.workspace, site, now))
    told = [s for s in each if not s.empty]
    if not told:
        return None
    alone = to.site_id is not None or len(sites) == 1
    kept = told[:SITES]
    subject = (
        f"Weekly summary: {told[0].site.name}" if alone else f"Weekly summary: {wording.sites(len(told))}"
    )
    if alone and told[0].week and (change := _change(*told[0].week.clicks)):
        subject += f", clicks {change}"
    first = told[0].site
    return Message(
        subject=one_line(subject),
        parts=[part for s in kept for part in _parts(s, base, alone)],
        footer=wording.footer(to, first, "a weekly summary of"),
        stop_url=wording.stop_url(base, first),
        more=len(told) - len(kept),
        more_url=f"{base}/sites",
        more_of="sites",
        body={"sites": [_body(s, base) for s in told]},
    )


# --- in words ------------------------------------------------------------------------------


def _day(day: date) -> str:
    return f"{day.day} {day:%B %Y}"


def _change(now: int | None, before: int | None) -> str:
    """`up 12%`, or nothing when that can't be said."""
    if now is None or not before:
        return ""
    percent = round(100 * (now - before) / before)
    if percent == 0:
        return ""
    return f"{'up' if percent > 0 else 'down'} {abs(percent):,}%"


def _figure(name: str, now: int | None, before: int | None, missing: tuple[int, int]) -> str:
    if now is None:
        return f"{name}: unknown, as {_days(missing[0])} of the week never came in"
    if before is None:
        return f"{name}: {now:,}. The week before has {_days(missing[1])} missing, so it isn't compared"
    if now == before:
        return f"{name}: {now:,}, the same as the week before"
    change = _change(now, before)
    return f"{name}: {now:,}, {f'{change} from' if change else 'from'} {before:,}"


def _days(n: int) -> str:
    return "1 day" if n == 1 else f"{n} days"


def _parts(s: SiteWeek, base: str, alone: bool) -> list[Part]:
    named = NAMED if alone else NAMED_EACH
    name = one_line(s.site.name)
    home = f"{base}/sites/{s.site.id}"

    def heading(text: str) -> str:
        return text if alone else f"{name}: {text[0].lower()}{text[1:]}"

    top = []
    if s.week:
        first, last = s.week.now
        top += [
            Line("", _figure("Clicks", *s.week.clicks, s.week.missing)),
            Line("", _figure("Impressions", *s.week.impressions, s.week.missing)),
        ]
        # As short as it can be said: "22 to 28 June 2026".
        shown = f"{first.day}"
        if (first.month, first.year) != (last.month, last.year):
            shown = f"{first.day} {first:%B}" if first.year == last.year else _day(first)
        title = f"{name}, {shown} to {_day(last)}"
    else:
        title = name
        top.append(Line("", s.why or "No figures from Search Console yet."))
    parts = [Part(title, top, tight=True, more_url=f"{home}/overview")]
    for by, moved in (("pages", s.week and s.week.pages), ("searches", s.week and s.week.searches)):
        if not moved:
            continue
        screen = f"{home}/search-console?range=7&by={'pages' if by == 'pages' else 'queries'}&show="
        for verb, show, rows in (("rose", "growing", moved.rose), ("fell", "declining", moved.fell)):
            if rows:
                lines = [Line("", f"{_name(r)}: {r.now:,} clicks, from {r.before:,}") for r in rows[:named]]
                what = heading(f"{by.capitalize()} that {verb}")
                parts.append(Part(what, lines, tight=True, more_url=screen + show))
    if s.alerts:
        lines = [
            Line(wording.LEVELS.get(a.severity, ""), one_line(a.title), "", f"{home}/alerts?open={a.id}")
            for a in s.alerts[:named]
        ]
        more = f"{home}/alerts" if len(s.alerts) > named else ""
        parts.append(Part(heading(f"Open alerts: {len(s.alerts)}"), lines, tight=True, more_url=more))
    if s.posts:
        lines = [Line(p.label, p.title, "", p.link) for p in s.posts[:named]]
        if len(s.posts) > named:
            lines.append(Line("", f"And {len(s.posts) - named} more"))
        parts.append(Part(heading("Sent to the website"), lines, tight=True))
    return parts


def _name(r: figures.Moved) -> str:
    """A search in quotes, or a page by its path."""
    if r.page is None:
        return f"“{one_line(r.name)}”"
    parts = urlsplit(r.name)
    return one_line(f"{parts.path or '/'}{f'?{parts.query}' if parts.query else ''}")


def _body(s: SiteWeek, base: str) -> dict:
    def pair(now, before) -> dict:
        return {"now": now, "before": before}

    def movers(found: figures.Movers | None) -> dict | None:
        if found is None:
            return None
        return {
            verb: [{"name": r.name, "clicks": pair(r.now, r.before)} for r in rows[:NAMED]]
            for verb, rows in (("rose", found.rose), ("fell", found.fell))
        }

    week = s.week
    return {
        "site": {"id": str(s.site.id), "name": s.site.name, "address": s.site.home},
        "week": week
        and {
            "start": str(week.now[0]),
            "end": str(week.now[1]),
            "clicks": pair(*week.clicks),
            "impressions": pair(*week.impressions),
            "days_missing": pair(*week.missing),
            "pages": movers(week.pages),
            "searches": movers(week.searches),
        },
        # Why there is no week, if so.
        "note": "" if week else s.why or "No figures from Search Console yet.",
        "open_alerts": len(s.alerts),
        "alerts": [
            {
                "id": str(a.id),
                "severity": a.severity,
                "title": a.title,
                "url": f"{base}/sites/{s.site.id}/alerts?open={a.id}",
            }
            for a in s.alerts[:NAMED]
        ],
        "posts": [{"what": p.label, "title": p.title, "link": p.link} for p in s.posts[:NAMED]],
        "posts_total": len(s.posts),
    }
