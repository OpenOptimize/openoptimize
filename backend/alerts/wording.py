"""What a message about alerts says, as an email, for Slack and for a webhook. See docs/decisions/0214.

Nothing here reads or writes anything."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

from sites.models import Site

from .models import Alert, Destination, Told

# More than this and the rest are counted. All of them are in the app.
LISTED = 20
LEVELS = dict(Alert.Severity.choices)
OVER = "Over"
# Slack cuts a message at 40,000 characters: https://docs.slack.dev/reference/methods/chat.postMessage/
SLACK_ROOM = 35_000
_ORDER = {Alert.Severity.LOOK: 0, Alert.Severity.WATCH: 1, Alert.Severity.GOOD: 2}


@dataclass(frozen=True)
class Line:
    """One alert, or the end of one."""

    label: str
    title: str
    what: str = ""
    url: str = ""


@dataclass(frozen=True)
class Part:
    heading: str
    lines: list[Line]
    # A short list, a line for each.
    tight: bool = False
    more_url: str = ""


@dataclass(frozen=True)
class Message:
    subject: str
    parts: list[Part]
    # Why it came, and how to stop it.
    footer: str
    stop_url: str
    intro: str = ""
    more: int = 0
    more_url: str = ""
    # What they are, when they aren't alerts.
    more_of: str = ""
    body: dict = field(default_factory=dict)


# Characters that aren't seen but change how the rest is read: controls, and those that turn the direction
# of text. A search or a title can hold them.
_UNSEEN = dict.fromkeys([*range(0x20), *range(0x7F, 0xA0)], " ") | dict.fromkeys(
    [*range(0x202A, 0x202F), *range(0x2066, 0x206A)]
)


def one_line(text: str) -> str:
    return " ".join(text.translate(_UNSEEN).split())


def alerts_url(base: str, site_id: UUID, more: str = "") -> str:
    return f"{base}/sites/{site_id}/alerts{more}"


def rank(severity: str) -> int:
    """The most serious first."""
    return _ORDER.get(severity, 9)


def footer(to: Destination, site: Site, what: str = "alerts for") -> str:
    whose = f"{what} {site.name if to.site_id else 'all sites'}"
    return f"OpenOptimize sends {one_line(whose)} here. To stop or change this, open Where alerts go:"


def sites(n: int) -> str:
    return "1 site" if n == 1 else f"{n} sites"


def stop_url(base: str, site: Site) -> str:
    return alerts_url(base, site.id, "?tab=settings#where")


def news(to: Destination, rows: list[Told], base: str) -> Message:
    """One message for them all, by site, with the most serious first and those over last."""
    S = Told.News
    order = sorted(
        rows,
        key=lambda r: (r.news == S.OVER, rank(r.alert.severity), r.alert.created, str(r.alert_id)),
    )
    new = [r for r in order if r.news == S.NEW]
    sites = {r.alert.site_id: r.alert.site for r in order}
    where = next(iter(sites.values())).name if len(sites) == 1 else f"{len(sites)} sites"
    if len(order) == 1:
        first = order[0]
        said = first.alert.title if new else f"Over: {first.alert.title}"
    elif new:
        said = f"{len(new)} new alert{'' if len(new) == 1 else 's'}"
    else:
        said = f"{len(order)} alerts are over"
    kept = order[:LISTED]
    parts = []
    for site in sorted(sites.values(), key=lambda s: (s.name.lower(), str(s.id))):
        lines = [_line(r, base) for r in kept if r.alert.site_id == site.id]
        if lines:
            parts.append(Part(one_line(site.name), lines))
    only = next(iter(sites.values()))
    # The place it is for, as the way to stop it is there.
    home = to.site or only
    return Message(
        subject=one_line(f"{said}: {where}"),
        parts=parts,
        footer=footer(to, home),
        stop_url=stop_url(base, home),
        more=len(order) - len(kept),
        more_url=alerts_url(base, only.id) if len(sites) == 1 else f"{base}/alerts",
        body={"alerts": [_body(r, base) for r in order]},
    )


def test(to: Destination, site: Site, base: str) -> Message:
    whose = site.name if to.site_id else "all sites"
    what = "alerts for" if to.levels else "a weekly summary of"
    return Message(
        subject=one_line(f"Test: {what} {whose}"),
        parts=[],
        footer=footer(to, site, what),
        stop_url=stop_url(base, site),
        intro=one_line(f"This is a test. {what[0].upper()}{what[1:]} {whose} will come here."),
        body={"test": True, "alerts": []},
    )


def _line(row: Told, base: str) -> Line:
    alert = row.alert
    over = row.news == Told.News.OVER
    return Line(
        label=OVER if over else LEVELS.get(alert.severity, ""),
        title=one_line(alert.title),
        what="" if over else one_line(alert.what),
        url=alerts_url(base, alert.site_id, f"?open={alert.id}{'&status=resolved' if over else ''}"),
    )


def began(alert: Alert) -> date | None:
    """The day it began, when that is known. A check that can't tell leaves the day it was first found."""
    return alert.began if alert.began and alert.since and alert.began < alert.since else None


def _body(row: Told, base: str) -> dict:
    alert = row.alert
    return {
        "id": str(alert.id),
        "news": row.news,
        "site": {"id": str(alert.site_id), "name": alert.site.name, "address": alert.site.home},
        "check": alert.check_name,
        "severity": alert.severity,
        "title": alert.title,
        "what": alert.what,
        "figures": alert.figures,
        "began": str(day) if (day := began(alert)) else None,
        "found": str(alert.since) if alert.since else None,
        "day": str(alert.day) if alert.day else None,
        "url": _line(row, base).url,
    }


def _labeled(line: Line) -> str:
    return f"{line.label}: {line.title}" if line.label else line.title


def _more(message: Message) -> str:
    of = message.more_of[:-1] if message.more == 1 else message.more_of
    return f"{message.more} more{f' {of}' if of else ''}"


def as_email(message: Message) -> str:
    blocks = [message.intro] if message.intro else []
    for part in message.parts:
        top = f"{part.heading}\n{'-' * min(len(part.heading), 60)}"
        if part.tight:
            lines = [f"{_labeled(x)}{f': {x.url}' if x.url else ''}" for x in part.lines]
            more = [f"See more: {part.more_url}"] if part.more_url else []
            blocks.append("\n".join([top, *lines, *more]))
            continue
        blocks.append(top)
        for line in part.lines:
            blocks.append("\n".join(x for x in (_labeled(line), line.what, line.url) if x))
    if message.more:
        blocks.append(f"And {_more(message)}:\n{message.more_url}")
    blocks.append(f"-- \n{message.footer}\n{message.stop_url}")
    return "\n\n".join(blocks) + "\n"


def plain(text: str) -> str:
    """Text Slack shows as it is. Without the three it asks to have escaped, no one's search can call a
    channel. It also makes a link of any whole web address, so one in a search or a title is parted by a
    character that isn't seen."""
    said = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return said.replace("://", ":\u2060//")


def _address(url: str) -> str:
    """One of ours, for a link."""
    return url.replace("&", "&amp;").replace("<", "%3C").replace(">", "%3E").replace("|", "%7C")


def _head(line: Line) -> str:
    title = f"<{_address(line.url)}|{plain(line.title)}>" if line.url else plain(line.title)
    return f"{plain(line.label)}: {title}" if line.label else title


def as_slack(message: Message) -> dict:
    blocks = [f"*{plain(message.subject)}*"]
    if message.intro:
        blocks.append(plain(message.intro))
    room = SLACK_ROOM
    cut = False
    for part in message.parts:
        said = _slack_part(part, len(message.parts) > 1)
        room -= len(said)
        if room < 0:
            # Slack would cut the end off itself, and how to stop these with it.
            cut = True
            break
        blocks.append(said)
    if cut:
        blocks.append(f"<{message.more_url}|There is more than fits in Slack>")
    elif message.more:
        blocks.append(f"<{message.more_url}|And {_more(message)}>")
    blocks.append(f"{plain(message.footer)} <{message.stop_url}|settings>")
    # No previews: a page linked to is no part of the message.
    return {"text": "\n\n".join(blocks), "unfurl_links": False, "unfurl_media": False}


def _slack_part(part: Part, named: bool) -> str:
    if part.tight:
        more = [f"<{part.more_url}|See more>"] if part.more_url else []
        return "\n".join([f"*{plain(part.heading)}*", *map(_head, part.lines), *more])
    lines = [f"{_head(line)}\n{plain(line.what)}" if line.what else _head(line) for line in part.lines]
    return "\n\n".join([f"*{plain(part.heading)}*", *lines] if named else lines)
