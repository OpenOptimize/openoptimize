"""Putting the Worker on a site in Cloudflare, and taking it off again. See docs/decisions/0240.

Everything is looked at before anything is changed. What isn't ours is never changed: a Worker is ours
only when it has both the name made here for this site on this install and our tag.

No transaction is open while Cloudflare is asked. `cloudflare_busy` keeps two from doing this to one
site at once.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import urlsplit

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import Workspace
from sites.models import Site, SiteScope

from . import cloudflare, logs, sending
from .cloudflare import Cloudflare, CloudflareError
from .models import CrawlerLog

log_error = logging.getLogger(__name__)

STARTS = "openoptimize-crawlers-"
TAG = "openoptimize-crawlers"
# Every step together, and then undoing them. Under the two minutes many proxies allow.
SECONDS = 60
UNDO_SECONDS = 30
BUSY = timedelta(seconds=SECONDS + UNDO_SECONDS + 30)

OTHER_WAYS = "Nothing was changed. Use WordPress or your server’s log instead"


class Problem(Exception):
    """Why it didn't work, in words for the person. Never anything Cloudflare or they wrote."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


def _said(error: CloudflareError) -> Problem:
    match error:
        case cloudflare.TokenRefused():
            return Problem(
                f"Cloudflare didn’t accept this token. Check all of it was copied, it hasn’t expired, and "
                f"it has {cloudflare.ZONE}.",
                400,
            )
        case cloudflare.NotPermitted():
            return Problem(f"This token is missing a permission: {error.needs}. Add it, then try again.", 400)
        case cloudflare.Throttled():
            return Problem(
                "Cloudflare took too long or wants a pause. Wait a few minutes, then try again.", 502
            )
        case cloudflare.Unreachable():
            return Problem("Cloudflare didn’t answer. Try again in a few minutes.", 502)
    return Problem("Cloudflare refused one of the steps. Add the Worker by hand instead.", 502)


# --- what the site covers ---------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """The part of the web the Worker goes on: the host of the site's home page, and the paths the
    site covers there. Each path is a prefix."""

    host: str
    paths: tuple[str, ...]

    def patterns(self) -> list[str]:
        return [f"{self.host}{path}*" for path in self.paths]


def place(site: Site) -> Place:
    host = (urlsplit(site.home).hostname or "").lower()
    scopes = SiteScope.objects.in_workspace(site.workspace_id).filter(
        site=site, host=host, kind=SiteScope.Kind.INCLUDE
    )
    # A `*` is only a wildcard at the end, so a path with its own is covered from there on.
    paths = sorted({scope.path.partition("*")[0] for scope in scopes} or {"/"}, key=lambda p: (len(p), p))
    kept: list[str] = []
    for path in paths:
        if not any(path.startswith(k) for k in kept):
            kept.append(path)
    return Place(host, tuple(kept))


def overlaps(pattern: str, where: Place) -> bool:
    """Whether a route someone has could get any request ours would, or the other way round."""
    _scheme, mark, rest = pattern.partition("://")
    host, slash, path = (rest if mark else pattern).partition("/")
    host, path = host.lower(), slash + path or "/"
    if not host.isascii():
        # Ours is always in ASCII, so the two can't be told apart by looking. Better to stop than to guess.
        return "xn--" in where.host
    if not (where.host.endswith(host[1:]) if host.startswith("*") else where.host == host):
        return False
    if path.endswith("*"):
        begins = path[:-1]
        return any(ours.startswith(begins) or begins.startswith(ours) for ours in where.paths)
    return any(path.startswith(ours) for ours in where.paths)


def worker_name(site: Site, origin: str) -> str:
    """The same each time for a site on this install, and for no other. The install's address is in it, as
    a copy of an install has the same sites with the same ids."""
    return STARTS + hashlib.sha256(f"{origin.lower()} {site.id}".encode()).hexdigest()[:20]


def _is_ours(worker: dict, name: str) -> bool:
    tags = worker.get("tags")
    return worker.get("name") == name and isinstance(tags, list) and TAG in tags


# --- looking, before anything is changed --------------------------------------------------------


@dataclass
class Look:
    account: str
    zone: str
    zone_name: str
    # Our own Worker from before, and which of its routes are there.
    worker: dict | None = None
    routes: list[dict] = field(default_factory=list)
    # Whether the DNS record was seen to go through Cloudflare. It can't be when the token may not look.
    proxied: bool = False


def _zone(cf: Cloudflare, host: str) -> dict:
    """The zone with the longest name that the host is in."""
    labels = host.split(".")
    idle = ""
    for n in range(len(labels) - 1):
        name = ".".join(labels[n:])
        for zone in cf.zones(name):
            if zone.get("status") == "active" and not zone.get("paused"):
                return zone
            idle = idle or name
    if idle:
        raise Problem(
            f"{idle} is in Cloudflare but isn’t active there. Finish setting it up, then try again."
        )
    raise Problem(
        f"This token can’t see a domain for {host} in Cloudflare. Check the domain is in that "
        "account, and that "
        "the token covers it.",
        400,
    )


def _check_dns(cf: Cloudflare, look: Look, host: str) -> None:
    # A wildcard only answers for a host with no record of its own, the nearest one first.
    names, rest = [host], host
    while rest != look.zone_name and "." in rest:
        rest = rest.partition(".")[2]
        names.append(f"*.{rest}")
    try:
        records = next((found for name in names if (found := cf.records(look.zone, name))), [])
    except cloudflare.NotPermitted:
        return
    for record in records:
        if str(record.get("content", "")).lower().rstrip(".").endswith(".pages.dev"):
            raise Problem(
                f"Cloudflare Pages serves {host}, and this can’t be added in front of it. {OTHER_WAYS}."
            )
    if records and not any(record.get("proxied") is True for record in records):
        raise Problem(
            f"{host} doesn’t go through Cloudflare: its DNS record is set to DNS only. Turn on the "
            "proxy for it in "
            "Cloudflare, then try again."
        )
    # With no record at all it may be a load balancer, which has none.
    look.proxied = bool(records)


def _look(cf: Cloudflare, where: Place, name: str) -> Look:
    zone = _zone(cf, where.host)
    look = Look(account=zone["account"]["id"], zone=zone["id"], zone_name=zone["name"])
    look.worker = cf.worker(look.account, name)
    if look.worker is not None and not _is_ours(look.worker, name):
        raise Problem(
            f"Cloudflare has a Worker called {name} without OpenOptimize’s tag, so it was left alone. "
            "Delete or "
            "rename it there, then try again."
        )
    for route in cf.routes(look.zone):
        script = route.get("script")
        if script == name:
            look.routes.append(route)
        elif overlaps(route["pattern"], where):
            raise Problem(_taken(route["pattern"], script))
    for domain in cf.domains(look.account, where.host):
        raise Problem(
            f"The Worker {_short(domain.get('service'))} already serves {where.host}, as its custom "
            f"domain. {OTHER_WAYS}."
        )
    _check_dns(cf, look, where.host)
    return look


def _short(text: object) -> str:
    return "".join(c for c in str(text) if c.isprintable())[:120]


def _taken(pattern: str, script: object) -> str:
    route = f"the route {_short(pattern)}"
    if not script:
        return f"In Cloudflare, {route} is set to run no Worker. {OTHER_WAYS}, or remove that route first."
    if str(script).startswith(STARTS):
        return (
            f"Another OpenOptimize already uses {route}, with the Worker {_short(script)}. Nothing "
            "was changed. If that was "
            "this install at an earlier address, delete that Worker in Cloudflare, then try again."
        )
    return (
        f"The Worker {_short(script)} already uses {route}, and only one Worker can run for a "
        f"request. {OTHER_WAYS}. If you "
        "added OpenOptimize’s Worker by hand, remove its route, then try again."
    )


# --- changing it, and undoing that ----------------------------------------------------------------


@dataclass
class Made:
    """What this run made in Cloudflare. Something asked for with no answer may be there too."""

    look: Look
    name: str
    worker: str = ""
    worker_unsure: bool = False
    routes: dict[str, str] = field(default_factory=dict)
    route_unsure: str = ""

    def undo(self, cf: Cloudflare) -> list[str]:
        """Take it all away, and say what couldn't be."""
        cf.allow(UNDO_SECONDS)
        left = []
        if self.route_unsure:
            try:
                for route in cf.routes(self.look.zone):
                    if route["pattern"] == self.route_unsure and route.get("script") == self.name:
                        self.routes[route["id"]] = route["pattern"]
            except CloudflareError:
                left.append(f"the route {self.route_unsure}")
        for route_id, pattern in self.routes.items():
            try:
                cf.delete_route(self.look.zone, route_id)
            except cloudflare.Missing:
                pass
            except CloudflareError:
                left.append(f"the route {pattern}")
        try:
            if self.worker_unsure:
                found = cf.worker(self.look.account, self.name)
                self.worker = found["id"] if found is not None and _is_ours(found, self.name) else ""
            if self.worker:
                cf.delete_worker(self.look.account, self.worker)
        except cloudflare.Missing:
            pass
        except CloudflareError:
            left.append(f"the Worker {self.name}")
        return left


def _install(cf: Cloudflare, made: Made, where: Place, code: bytes) -> tuple[list[str], bool]:
    """The Worker, then its routes, so that no route ever leads to an empty one."""
    look, name = made.look, made.name
    if look.worker is None:
        made.worker_unsure = True
        try:
            made.worker = cf.make_worker(look.account, name, [TAG])["id"]
        except (cloudflare.Exists, cloudflare.NotPermitted, cloudflare.Refused, cloudflare.Throttled):
            made.worker_unsure = False
            raise
        made.worker_unsure = False
    worker = made.worker or look.worker["id"]
    cf.put_code(look.account, worker, sending.SENDERS["worker"].file, code)
    there = {route["pattern"]: route for route in look.routes}
    mine = []
    for pattern in where.patterns():
        if pattern in there:
            mine.append({"id": there[pattern]["id"], "pattern": pattern, "script": name})
            continue
        made.route_unsure = pattern
        try:
            route = cf.make_route(look.zone, pattern, name)
        except cloudflare.Exists:
            made.route_unsure = ""
            raise Problem(
                f"Something else took the route {pattern} just now. Look in Cloudflare, then try again."
            ) from None
        except (cloudflare.NotPermitted, cloudflare.Refused, cloudflare.Throttled):
            made.route_unsure = ""
            raise
        made.route_unsure = ""
        made.routes[route["id"]] = pattern
        mine.append({"id": route["id"], "pattern": pattern, "script": name})
    opened = True
    for route in mine:
        try:
            opened = cf.fail_open(look.zone, route) and opened
        except CloudflareError:
            # The rest works. The screen says to set this by hand.
            opened = False
    return [route["pattern"] for route in mine], opened


# --- the whole of it ----------------------------------------------------------------------------


def _begin(workspace: Workspace, user_id, site_id) -> CrawlerLog:
    """The site's log, kept for this alone until `_end`."""
    now = timezone.now()
    with transaction.atomic():
        log = logs.hold_own(workspace, user_id, site_id)
        free = CrawlerLog.objects.in_workspace(workspace).filter(
            Q(cloudflare_busy__isnull=True) | Q(cloudflare_busy__lt=now), id=log.id
        )
        if not free.update(cloudflare_busy=now + BUSY):
            raise Problem(
                "Someone is already changing this site’s Cloudflare connection. Wait a minute, then try "
                "again."
            )
    return log


def _end(log: CrawlerLog) -> None:
    CrawlerLog.objects.in_workspace(log.workspace_id).filter(id=log.id).update(cloudflare_busy=None)


def connect(workspace: Workspace, user_id, site_id, origin: str, token: str) -> str:
    """Put the Worker on the site, or bring the one there up to date. Gives what else the person
    should know, or nothing. Raises `Problem`, `logs.NotAllowed` or `logs.Gone`."""
    log = _begin(workspace, user_id, site_id)
    try:
        return _connect(workspace, user_id, log, origin, token)
    except CloudflareError as e:
        raise _said(e) from None
    finally:
        _end(log)


def _connect(workspace: Workspace, user_id, log: CrawlerLog, origin: str, token: str) -> str:
    site = Site.objects.in_workspace(workspace).filter(id=log.site_id).first()
    if site is None:
        raise logs.Gone
    where, name = place(site), worker_name(site, origin)
    cf = Cloudflare(token, SECONDS)
    look = _look(cf, where, name)

    had = logs.of_site(workspace, site.id)
    if had is not None and had.token_hash and not had.secret():
        raise Problem("This site’s secret can’t be read any more. Make a new one first, then try again.")
    new = had is None or not had.token_hash
    if new:
        logs.turn_on(workspace, user_id, site.id)
    log = logs.of_site(workspace, site.id)
    secret = log.secret() if log is not None else None
    if not secret:
        raise logs.Gone
    made = Made(look, name)
    try:
        code = sending.made("worker", f"{origin}/api/crawler-logs/{log.id}", secret)
        patterns, opened = _install(cf, made, where, code)
        _save(workspace, user_id, log, look.zone_name, name, patterns, opened)
    except Exception as e:
        left = made.undo(cf)
        if new:
            logs.take_back(log)
        if not isinstance(e, (CloudflareError, Problem, logs.NotAllowed, logs.Gone)):
            # Ours to fix, and told apart by its kind alone: its words could have anything in them.
            log_error.error("Could not connect Cloudflare: %s", type(e).__name__)
            e = Problem(
                "Something went wrong, so this was undone. Try again, or add the Worker by hand.", 500
            )
        if left:
            why = _said(e) if isinstance(e, CloudflareError) else e
            words = str(why) or "The site or your access to it changed."
            raise Problem(
                f"{words} Undoing it didn’t finish. Still in Cloudflare, for you to delete there: "
                f"{' and '.join(left)}.",
                getattr(why, "status", 409),
            ) from None
        raise e from None
    return (
        ""
        if look.proxied
        else (
            f"OpenOptimize couldn’t check that {where.host} goes through Cloudflare. If no data "
            "comes, check its DNS record is "
            "set to Proxied."
        )
    )


def _save(
    workspace, user_id, log: CrawlerLog, zone: str, name: str, patterns: list[str], opened: bool
) -> None:
    with transaction.atomic():
        now = logs.hold_own(workspace, user_id, log.site_id)
        if now.id != log.id or now.token_hash != log.token_hash:
            raise Problem("This site’s secret changed while this was going on. Try again.")
        CrawlerLog.objects.in_workspace(workspace).filter(id=log.id).update(
            cloudflare_zone=zone,
            cloudflare_worker=name,
            cloudflare_routes=patterns,
            cloudflare_fail_open=opened,
            cloudflare_connected_at=timezone.now(),
        )


def remove(workspace: Workspace, user_id, site_id, token: str) -> None:
    """Take the Worker and its routes out of Cloudflare. The site's address still works after."""
    log = _begin(workspace, user_id, site_id)
    try:
        if not log.cloudflare_worker:
            raise Problem("This site isn’t connected to Cloudflare.")
        _remove(Cloudflare(token, SECONDS), log)
        with transaction.atomic():
            logs.hold_own(workspace, user_id, site_id)
            CrawlerLog.objects.in_workspace(workspace).filter(id=log.id).update(**logs.NO_CLOUDFLARE)
    except CloudflareError as e:
        raise _said(e) from None
    finally:
        _end(log)


def _remove(cf: Cloudflare, log: CrawlerLog) -> None:
    name = log.cloudflare_worker
    zone = next(iter(cf.zones(log.cloudflare_zone)), None)
    if zone is None:
        raise Problem(
            f"This token can’t see {log.cloudflare_zone} in Cloudflare. Check it covers that domain.", 400
        )
    account = zone["account"]["id"]
    worker = cf.worker(account, name)
    if worker is not None and not _is_ours(worker, name):
        raise Problem(
            f"The Worker {name} no longer has OpenOptimize’s tag, so it was left alone. Delete it in "
            "Cloudflare."
        )
    # By the Worker's name, which only this site's has. A route left behind with no Worker is ours as well.
    routes = [route for route in cf.routes(zone["id"]) if route.get("script") == name]
    gone = 0
    try:
        for route in routes:
            cf.delete_route(zone["id"], route["id"])
            gone += 1
        if worker is not None:
            cf.delete_worker(account, worker["id"])
    except CloudflareError as e:
        if isinstance(e, cloudflare.Missing):
            raise Problem("Something in Cloudflare changed meanwhile. Try again to finish.") from None
        why = _said(e)
        left = [f"the route {_short(route['pattern'])}" for route in routes[gone:]]
        left += [f"the Worker {name}"] if worker is not None else []
        raise Problem(f"{why} Still in Cloudflare: {' and '.join(left)}.", why.status) from None
