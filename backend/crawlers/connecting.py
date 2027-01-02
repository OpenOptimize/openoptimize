"""Putting the Worker on a site in Cloudflare, and taking it off again. See docs/decisions/0240.

Everything is looked at before anything is changed. What isn't ours is never changed: a Worker is ours
only when it has both the name made here for this site on this install and our tag.

No transaction is open while Cloudflare is asked. `cloudflare_busy` keeps two from doing this to one
site at once.
"""

from __future__ import annotations

import hashlib
import logging
import re
import string
import unicodedata
from dataclasses import dataclass, field
from datetime import timedelta
from urllib.parse import quote, unquote, urlsplit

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
        case cloudflare.Cut():
            return Problem(
                "Cloudflare sent only part of a list, so OpenOptimize can’t tell what else is there. Add the "
                "Worker by hand instead.",
                502,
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
    # Letters outside ASCII are asked for in their encoded form, which is what a route is held against.
    starts = {quote(scope.path.partition("*")[0], safe=string.punctuation) for scope in scopes}
    paths = sorted(starts or {"/"}, key=lambda p: (len(p), p))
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
    begins, ours = _plain(path.removesuffix("*")), [_plain(p) for p in where.paths]
    if begins is None or None in ours:
        return True
    # Both as they are and with accents joined to their letters: joining alone would hide that `/cafe*` gets
    # a path whose accent is a letter of its own.
    for same in (str, lambda text: unicodedata.normalize("NFC", text)):
        start = same(begins)
        for our in map(same, ours):
            if start.startswith(our) or (path.endswith("*") and our.startswith(start)):
                return True
    return False


def _plain(path: str) -> str | None:
    """A path with nothing encoded, as one address can be written both ways. None when it can't be told,
    such as half a letter or something encoded twice."""
    try:
        plain = unquote(path, errors="strict")
    except UnicodeDecodeError:
        return None
    return None if re.search("%[0-9A-Fa-f]{2}", plain) else plain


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
    # What its DNS records couldn't tell, in words for the person, or empty.
    note: str = ""


def _in_use(zone: dict) -> bool:
    return zone.get("status") == "active" and not zone.get("paused")


def _zone(cf: Cloudflare, host: str) -> dict:
    """The zone with the longest name that the host is in."""
    labels = host.split(".")
    idle = ""
    for n in range(len(labels) - 1):
        name = ".".join(labels[n:])
        for zone in cf.zones(name):
            if _in_use(zone):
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
        look.note = (
            f"This token can’t read DNS, so OpenOptimize couldn’t check that {host} goes through "
            "Cloudflare, or "
            "that Cloudflare Pages doesn’t serve it. If no data comes, check both."
        )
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
    if not records:
        # It may be a load balancer, which has none.
        look.note = (
            f"OpenOptimize found no DNS record for {host}, so it couldn’t check that it goes "
            "through Cloudflare. "
            "If no data comes, check that."
        )


def _look(cf: Cloudflare, where: Place, name: str, log: CrawlerLog) -> Look:
    zone = _zone(cf, where.host)
    if log.cloudflare_worker and log.cloudflare_zone != zone["name"]:
        # Going on would lose sight of what is there, and it would run for good.
        raise Problem(
            f"This site is still connected on {log.cloudflare_zone}. Nothing was changed. Press Remove from "
            f"Cloudflare first, then connect it on {zone['name']}."
        )
    if log.cloudflare_worker and log.cloudflare_worker != name:
        raise Problem(
            "This site was connected while OpenOptimize was at another address. Nothing was "
            "changed. If it has "
            "moved, press Remove from Cloudflare first, then connect. If this is a copy of it, "
            "leave that Worker "
            "to the other one."
        )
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
        if left:
            # A route to a Worker that is gone could break the site, so it stays until the route has gone.
            return left + ([f"the Worker {self.name}"] if self.worker else [])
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


def _install(cf: Cloudflare, made: Made, where: Place, code: bytes) -> bool:
    """The Worker, then its routes, so that no route ever leads to an empty one.
    Gives whether Cloudflare said every route fails open."""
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
    unsaid = []
    for pattern in where.patterns():
        if pattern in there:
            unsaid.append(there[pattern])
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
        if route.get(cloudflare.FAIL_OPEN) is not True:
            unsaid.append({"id": route["id"], "pattern": pattern, "script": name})
    opened = True
    for route in unsaid:
        try:
            opened = cf.fail_open(look.zone, route) and opened
        except CloudflareError:
            # The rest works. The screen says to set this by hand.
            opened = False
    return opened


def _tidy(cf: Cloudflare, log: CrawlerLog, look: Look, where: Place) -> str:
    """Take away the routes put there before that the site no longer covers, now the new ones are in. Gives
    what the person should know. A route someone else led to our Worker is theirs, and left."""
    wanted = where.patterns()
    before = [route for route in look.routes if route["pattern"] not in wanted]
    stuck, theirs = [], []
    for route in before:
        if route["pattern"] not in log.cloudflare_routes:
            theirs.append(route["pattern"])
            continue
        try:
            cf.delete_route(look.zone, route["id"])
        except cloudflare.Missing:
            pass
        except CloudflareError:
            stuck.append(route["pattern"])
    # What couldn't be taken away is still shown, and tried again the next time.
    CrawlerLog.objects.in_workspace(log.workspace_id).filter(
        id=log.id, cloudflare_worker=log.cloudflare_worker
    ).update(cloudflare_routes=wanted + stuck)
    said = []
    if stuck:
        said.append(
            f"The Worker still runs on {' and '.join(map(_short, stuck))}, which the site no longer covers. "
            "Connect again to take that away, or delete the route in Cloudflare."
        )
    if theirs:
        said.append(
            f"The Worker also runs on {' and '.join(map(_short, theirs))}. OpenOptimize has no "
            "record of adding "
            "that, so it was left."
        )
    return " ".join(said)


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
    look = _look(cf, where, name, log)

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
        opened = _install(cf, made, where, code)
        old = [r["pattern"] for r in look.routes if r["pattern"] in log.cloudflare_routes]
        patterns = where.patterns()
        patterns += [pattern for pattern in old if pattern not in patterns]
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
    log.cloudflare_worker = name
    return " ".join(filter(None, (look.note, _tidy(cf, log, look, where))))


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


def forget(workspace: Workspace, user_id, site_id) -> None:
    """Let go of a Worker the person says is gone. Cloudflare isn't asked, as its domain may have left the
    account, and the site could then never be connected on another."""
    log = _begin(workspace, user_id, site_id)
    try:
        CrawlerLog.objects.in_workspace(workspace).filter(id=log.id).update(**logs.NO_CLOUDFLARE)
    finally:
        _end(log)


def _remove(cf: Cloudflare, log: CrawlerLog) -> None:
    name = log.cloudflare_worker
    # A domain that moved accounts can be in both for a while. Ours may be in either, so each is looked in
    # before anything is changed or forgotten.
    zones = sorted(cf.zones(log.cloudflare_zone), key=_in_use, reverse=True)
    if not zones:
        raise Problem(
            f"This token can’t see {log.cloudflare_zone} in Cloudflare. Check it covers that domain. If the "
            "domain has left Cloudflare, or you deleted the Worker there, press I’ve deleted it myself.",
            400,
        )
    # By the Worker's name, which only this site's has. A route left behind with no Worker is ours as well.
    routes = [(z["id"], r) for z in zones for r in cf.routes(z["id"]) if r.get("script") == name]
    workers = []
    for account in dict.fromkeys(zone["account"]["id"] for zone in zones):
        worker = cf.worker(account, name)
        if worker is not None and not _is_ours(worker, name):
            raise Problem(
                f"The Worker {name} no longer has OpenOptimize’s tag, so it was left alone. Delete it in "
                "Cloudflare."
            )
        if worker is not None:
            workers.append((account, worker["id"]))
    if not routes and not workers and not _in_use(zones[0]):
        raise Problem(
            f"{log.cloudflare_zone} isn’t active in the account this token is for, and "
            "the Worker isn’t there. "
            "Use a token for the account the domain is in now. If you deleted the Worker, press I’ve deleted "
            "it myself."
        )
    left = [f"the route {_short(route['pattern'])}" for _, route in routes]
    left += [f"the Worker {name}" for _ in workers]
    try:
        for zone_id, route in routes:
            cf.delete_route(zone_id, route["id"])
            left.pop(0)
        for account, worker_id in workers:
            cf.delete_worker(account, worker_id)
            left.pop(0)
    except cloudflare.Missing:
        raise Problem("Something in Cloudflare changed meanwhile. Try again to finish.") from None
    except CloudflareError as e:
        why = _said(e)
        raise Problem(f"{why} Still in Cloudflare: {' and '.join(left)}.", why.status) from None
