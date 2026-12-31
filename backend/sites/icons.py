"""The small icon beside a website's name. See docs/decisions/0098.

A site's host is only ever a value inside one fixed address at Google. We never connect to the
site itself, and never follow a redirect. What comes back is drawn again as a small PNG, so
nothing is kept or served that we did not make.
"""

from __future__ import annotations

import asyncio
import io
import logging
import struct
import time
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import httpx
from django.conf import settings
from django.db import connection
from django.http import HttpResponse
from django.utils import timezone
from ninja.errors import HttpError
from PIL import Image

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Brief, Job
from briefs.uploads import kind_of

from .addresses import Refused, public_host
from .models import SiteIcon

log = logging.getLogger(__name__)

JOB_KIND = "site_icons"
# Where Google's better known google.com/s2/favicons sends every request on to. Asked directly,
# so a redirect never has to be followed.
GOOGLE = "https://t1.gstatic.com/faviconV2"
# Nothing about this install or the person looking. Unpacked, a small answer could be a huge one, so
# none is taken packed.
HEADERS = {"User-Agent": "OpenOptimizeBot", "Accept-Encoding": "identity"}
SIZE = 64
MAX_BYTES = 100_000
# The widest picture worth decoding. A small file can unpack to a very large one.
MAX_SIDE = 1024
# One lookup from start to finish, and one job's lookups together.
LOOKUP_SECONDS = 5.0
JOB_SECONDS = 60.0
AT_ONCE = 6
# The most sites one brief can have looked up. A brief reads far fewer pages than this.
MAX_HOSTS = 200
# The most new sites one workspace can have looked up in an hour. Many briefs fit in it; a script
# adding sites for the sake of the lookups does not.
MAX_AN_HOUR = 1000
KEEP_ICON = timedelta(days=30)
KEEP_NONE = timedelta(days=7)
# A lookup that failed, or that no worker got to, is not asked for again before this.
ASK_AGAIN = timedelta(minutes=30)
# How long a screen is told an icon may still be on its way: a full job, after a wait for its turn.
ON_ITS_WAY = timedelta(minutes=2)
FORGET_AFTER = timedelta(days=180)
BROWSER_SECONDS = 365 * 24 * 60 * 60

_FORMATS = {"image/png": "PNG", "image/jpeg": "JPEG", "image/gif": "GIF", "image/webp": "WEBP"}
_ICO = b"\x00\x00\x01\x00"


class Unsure(Exception):
    """Google gave no answer either way, so nothing is learned about the site."""


def host_of(address: object) -> str | None:
    """The site an address is on, without a leading www, or None if it is not a public web name."""
    if not isinstance(address, str):
        return None
    try:
        parts = urlsplit(address.strip())
        if parts.scheme not in ("http", "https") or not parts.hostname:
            return None
        return public_host(parts.hostname.removeprefix("www."))
    except (Refused, ValueError):
        return None


def of_brief(brief: Brief, *, shared: bool = False) -> list[str]:
    """The sites a brief lists: the pages found, the pages read, and the pages AI answers cited.

    A share link's reader is never sent the pages found, which are for choosing from, so their
    sites are left out for one.
    """
    data = brief.data if isinstance(brief.data, dict) else {}
    ai = data.get("ai") if isinstance(data.get("ai"), dict) else {}
    samples = [s for s in ai.get("samples") or [] if isinstance(s, dict)]
    rows = [
        *(data.get("competitors") or []),
        *([] if shared else brief.found or []),
        *(c for s in samples for c in s.get("citations") or []),
    ]
    hosts = (host_of(row.get("url")) for row in rows if isinstance(row, dict))
    return list(dict.fromkeys(h for h in hosts if h))[:MAX_HOSTS]


def wanted(workspace: Workspace, hosts: Iterable[str]) -> dict:
    """The icons kept for these sites, and whether more may be on their way.

    The caller decides which hosts: only sites already in what the person may see. A site not
    looked up yet, or not for a while, is left to the worker, so no request waits for Google.
    """
    if not settings.SITE_ICONS:
        return {"icons": {}, "waiting": False}
    hosts = sorted(set(hosts))
    now = timezone.now()
    known = {
        row["host"]: row
        for row in SiteIcon.objects.filter(host__in=hosts).values("host", "key", "found", "asked", "answered")
    }
    due = [host for host in hosts if host not in known or _due(known[host], now)]
    due = due[: _left(workspace, now)] if due else []
    mine = _claim(due, now) if due else []
    if mine:
        jobs.enqueue(workspace, JOB_KIND, {"hosts": mine})
    waiting = bool(mine) or any(
        row["asked"] > now - ON_ITS_WAY and (row["answered"] is None or row["answered"] < row["asked"])
        for row in known.values()
    )
    icons = {host: f"/api/site-icons/{row['key']}" for host, row in known.items() if row["found"]}
    return {"icons": icons, "waiting": waiting}


def _due(row: dict, now: datetime) -> bool:
    if row["asked"] > now - ASK_AGAIN:
        return False
    return row["answered"] is None or row["answered"] < now - (KEEP_ICON if row["found"] else KEEP_NONE)


def _left(workspace: Workspace, now: datetime) -> int:
    """How many more sites this workspace may have looked up in the hour to now."""
    recent = Job.objects.in_workspace(workspace).filter(kind=JOB_KIND, created__gt=now - timedelta(hours=1))
    asked = sum(len(payload.get("hosts") or []) for payload in recent.values_list("payload", flat=True))
    return max(0, MAX_AN_HOUR - asked)


def _claim(hosts: list[str], now: datetime) -> list[str]:
    """Mark these sites as being asked about, and return the ones no other request had marked.

    One statement of its own: two screens opened together never both send a site to the worker.
    The hosts are sorted, so two of these never wait on each other.
    """
    table = SiteIcon._meta.db_table
    rows = ", ".join(["(%s, %s, false, %s)"] * len(hosts))
    values = [value for host in hosts for value in (host, uuid.uuid4(), now)]
    with connection.cursor() as cursor:
        cursor.execute(
            f"""
            INSERT INTO {table} (host, key, found, asked) VALUES {rows}
            ON CONFLICT (host) DO UPDATE SET asked = EXCLUDED.asked WHERE {table}.asked <= %s
            RETURNING host
            """,
            [*values, now - ASK_AGAIN],
        )
        return sorted(host for (host,) in cursor.fetchall())


def run(job: Job) -> None:
    """Look up a job's sites. A site Google was not sure about, or that time ran out for, is left
    as it was and asked about again the next time someone looks."""
    hosts = [h for h in job.payload.get("hosts") or [] if isinstance(h, str)]
    if not settings.SITE_ICONS:
        return
    ends = time.monotonic() + JOB_SECONDS
    for start in range(0, len(hosts), AT_ONCE):
        if time.monotonic() > ends:
            log.info("Out of time for site icons: %s left", len(hosts) - start)
            break
        some = hosts[start : start + AT_ONCE]
        for host, answer in zip(some, asyncio.run(_look_up(some)), strict=True):
            if not isinstance(answer, Unsure):
                _keep(host, None if answer is None else picture(answer))


async def _look_up(hosts: list[str]) -> list[bytes | None | Unsure]:
    async with httpx.AsyncClient(timeout=LOOKUP_SECONDS, follow_redirects=False) as client:
        return await asyncio.gather(*(_answer(client, host) for host in hosts))


async def _answer(client: httpx.AsyncClient, host: str) -> bytes | None | Unsure:
    try:
        # The client's own timeout starts again with every read, so a server that sends a byte at a
        # time, in its headers or its body, would never reach it. This one ends the lookup wherever
        # it has got to, which only async code can do.
        async with asyncio.timeout(LOOKUP_SECONDS):
            return await fetch(client, host)
    except (httpx.HTTPError, Refused, TimeoutError, Unsure) as e:
        log.info("No answer about the icon of %s: %s", host, type(e).__name__)
        return Unsure()


async def fetch(client: httpx.AsyncClient, host: str) -> bytes | None:
    """What Google has for a site, or None when it says it has nothing. Raises when it can't say."""
    asked = {
        "client": "SOCIAL",
        "type": "FAVICON",
        "fallback_opts": "TYPE,SIZE,URL",
        "url": f"http://{public_host(host)}",
        "size": str(SIZE),
    }
    async with client.stream("GET", GOOGLE, params=asked, headers=HEADERS) as response:
        # A site Google does not know is a 404 with a picture of a globe in it. That is not its icon.
        if response.status_code in (400, 404):
            return None
        if response.status_code != 200:
            raise Unsure(response.status_code)
        body = bytearray()
        async for chunk in response.aiter_raw():
            body += chunk
            if len(body) > MAX_BYTES:
                return None
    return bytes(body)


def picture(raw: bytes) -> bytes | None:
    """The icon drawn again as a small PNG, or None if the bytes are not a picture we take.

    What the bytes are is read from the bytes, never from what was said about them. SVG is not
    taken: it can carry script.
    """
    kind = "ICO" if raw.startswith(_ICO) else _FORMATS.get(kind_of(raw) or "")
    if kind is None or (kind == "ICO" and not _small_ico(raw)):
        return None
    try:
        with Image.open(io.BytesIO(raw), formats=[kind]) as image:
            if max(image.size) > MAX_SIDE:
                return None
            drawn = image.convert("RGBA")
        drawn.thumbnail((SIZE, SIZE))
        out = io.BytesIO()
        drawn.save(out, "PNG", optimize=True)
    # Pillow raises many kinds of error for a broken file, and none of them is worth more than letters.
    except Exception as e:
        log.info("Unreadable site icon: %s", type(e).__name__)
        return None
    return out.getvalue()


def _small_ico(raw: bytes) -> bool:
    """Whether every picture in an ICO file is small. Its directory can say one size and the picture
    inside be another, so each picture's own header is read before any is unpacked."""
    try:
        (count,) = struct.unpack_from("<H", raw, 4)
        for n in range(count):
            size, start = struct.unpack_from("<II", raw, 6 + 16 * n + 8)
            inside = raw[start : start + size]
            if kind_of(inside) == "image/png":
                width, height = struct.unpack_from(">II", inside, 16)
            else:
                # A bitmap in an icon says twice its height, for the mask below it.
                width, height = struct.unpack_from("<ii", inside, 4)
                height = abs(height) // 2
            if not (0 < width <= MAX_SIDE and 0 < height <= MAX_SIDE):
                return False
    except struct.error:
        return False
    return count > 0


def _keep(host: str, png: bytes | None) -> None:
    now = timezone.now()
    kept = SiteIcon.objects.filter(host=host)
    # A picture's address is kept by browsers for a year, so a changed picture gets a new one.
    if png is not None and kept.filter(found=True, data=png).exists():
        kept.update(answered=now)
        return
    kept.update(key=uuid.uuid4(), found=png is not None, data=png, answered=now)


def forget() -> int:
    """Drop sites nobody has looked at for a long time: one still on a screen is asked about monthly."""
    return SiteIcon.objects.filter(asked__lt=timezone.now() - FORGET_AFTER).delete()[0]


def serve(key: uuid.UUID) -> HttpResponse:
    """An icon by its unguessable key. This never looks one up."""
    data = (
        SiteIcon.objects.filter(key=key, found=True).values_list("data", flat=True).first()
        if settings.SITE_ICONS
        else None
    )
    if data is None:
        raise HttpError(404, "Icon not found")
    response = HttpResponse(bytes(data), content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["Cache-Control"] = f"public, max-age={BROWSER_SECONDS}, immutable"
    return response
