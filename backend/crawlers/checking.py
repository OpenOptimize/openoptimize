"""Whether a request is from the crawler it says it is, by the way its maker gives. See
docs/decisions/0186.

Done by the job that counts, before its transaction, as it asks other servers: a maker's list of
ranges, read once a day while something needs it, and the DNS. The address is not kept after.
"""

from __future__ import annotations

import logging
import socket
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import timedelta
from fnmatch import fnmatchcase
from ipaddress import IPv4Address, IPv6Address

import httpx
from django.db.models import Q
from django.utils import timezone

from engine.fetch import Blocked, is_public, read_site_file

from . import ranges
from .models import Check, RangeList
from .ranges import Method, Ranges
from .taking import Request

log = logging.getLogger(__name__)

FRESH = timedelta(days=1)
TRY_AGAIN = timedelta(hours=1)
# A list that couldn't be read for this long says nothing about who isn't in it.
STALE = timedelta(days=7)
# How long a range that has left a list still counts, and how old a request can be for its address
# not being in the list to mean anything: makers move their crawlers, and publish only today's.
KEPT = timedelta(days=30)
LIST_MAX_BYTES = 5_000_000
# For everything one batch has to ask the DNS. Whatever isn't answered by then can't be checked.
DNS_SECONDS = 20
# For all the lists a batch needs that are due, read side by side.
LISTS_SECONDS = 45
DNS_KEPT_SECONDS = 3600
DNS_KEPT = 20_000

type Address = IPv4Address | IPv6Address

_LISTS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="crawler-lists")
_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="crawler-dns")
# What the DNS said lately, in memory only: a crawler asks for many pages from one address.
_answers: dict[tuple[str, tuple[str, ...]], tuple[float, bool]] = {}


# --- lists -----------------------------------------------------------------------------------


def _read(name: str) -> list[str] | None:
    address, _, part = ranges.address_of(name).partition("#")
    try:
        body, _final, _type = read_site_file(address, limit=LIST_MAX_BYTES)
        return ranges.parse(body, part)
    except (Blocked, httpx.HTTPError, httpx.InvalidURL, ValueError, OSError) as e:
        log.warning("Could not read the crawler ranges at %s: %s", address, type(e).__name__)
        return None


def refresh(names: Iterable[str]) -> None:
    """Read again any of these lists that is due. One that can't be read keeps what it had."""
    names = set(names)
    now = timezone.now()
    RangeList.objects.bulk_create([RangeList(name=n) for n in sorted(names)], ignore_conflicts=True)
    due = Q(read_at=None) | Q(read_at__lt=now - FRESH)
    rested = Q(tried_at=None) | Q(tried_at__lt=now - TRY_AGAIN)
    wanted = RangeList.objects.filter(due, rested, name__in=names).values_list("name", flat=True)
    # Claimed first, so two workers don't both ask.
    mine = [name for name in wanted if RangeList.objects.filter(due, rested, name=name).update(tried_at=now)]
    reading = {_LISTS.submit(_read, name): name for name in mine}
    done, late = wait(reading, timeout=LISTS_SECONDS)
    for future in late:
        future.cancel()
        log.warning("The crawler ranges at %s took too long", ranges.address_of(reading[future]))
    for future in done:
        name, found = reading[future], future.result()
        if found is None:
            continue
        today, oldest = now.date().isoformat(), (now - KEPT).date().isoformat()
        before = RangeList.objects.get(name=name).entries
        entries = {r: seen for r, seen in before.items() if seen >= oldest} | dict.fromkeys(found, today)
        RangeList.objects.filter(name=name).update(entries=entries, read_at=now)


# --- the DNS ---------------------------------------------------------------------------------

# What the resolver says when there is no such name, rather than that it couldn't find out.
_NO_NAME = {1, 4}  # HOST_NOT_FOUND and NO_DATA, in netdb.h
_NO_ADDRESS = {socket.EAI_NONAME, getattr(socket, "EAI_NODATA", socket.EAI_NONAME)}


def _named(ip: str, masks: tuple[str, ...]) -> bool | None:
    """Whether the address has one of these names, and the name has the address. Anyone can give
    their own address any name, so only the second proves it. None when the DNS didn't say."""
    try:
        name, others, _ = socket.gethostbyaddr(ip)
    except socket.herror as e:
        return False if e.errno in _NO_NAME else None
    except OSError as e:
        return False if isinstance(e, socket.gaierror) and e.errno in _NO_ADDRESS else None
    sure = True
    for each in (name, *others):
        host = each.lower().rstrip(".")
        if not any(fnmatchcase(host, mask) for mask in masks):
            continue
        try:
            back = {ranges.plain(str(info[4][0])) for info in socket.getaddrinfo(host, None)}
        except socket.gaierror as e:
            sure = sure and e.errno in _NO_ADDRESS
            continue
        except (OSError, UnicodeError):
            sure = False
            continue
        if ranges.plain(ip) in back:
            return True
    return False if sure else None


def _ask(wanted: set[tuple[str, tuple[str, ...]]]) -> dict[tuple[str, tuple[str, ...]], bool | None]:
    now = time.monotonic()
    found: dict[tuple[str, tuple[str, ...]], bool | None] = {
        key: held[1] for key in wanted if (held := _answers.get(key)) and held[0] > now
    }
    asked = {_POOL.submit(_named, *key): key for key in wanted if key not in found}
    done, late = wait(asked, timeout=DNS_SECONDS)
    for future in late:
        future.cancel()
    if len(_answers) + len(done) > DNS_KEPT:
        _answers.clear()
    for future in done:
        said = future.result() if future.exception() is None else None
        found[asked[future]] = said
        if said is not None:
            _answers[asked[future]] = (now + DNS_KEPT_SECONDS, said)
    return found


# --- one batch -------------------------------------------------------------------------------


def _lists(names: set[str]) -> tuple[dict[str, Ranges], set[str]]:
    """What each list has, and which of them are new enough to say who isn't in them."""
    held = list(RangeList.objects.filter(name__in=names).exclude(read_at=None))
    since = timezone.now() - STALE
    return {row.name: Ranges(row.entries) for row in held}, {r.name for r in held if r.read_at >= since}


def check(requests: list[Request]) -> list[str]:
    """Verified, failed or none for each request. Asks other servers, so never in a transaction."""
    methods = ranges.methods()
    asked: dict[tuple[str, str], Address] = {}
    for key in {(r.crawler, r.ip) for r in requests if r.ip and r.crawler in methods}:
        ip = ranges.plain(key[1])
        # An address of the site's own network, such as a proxy in front of it, says nothing.
        if ip is not None and is_public(str(ip)):
            asked[key] = ip
    needed = {name for crawler, _ip in asked for name in methods[crawler].lists}
    refresh(needed)
    held, current = _lists(needed)
    spoken = {crawler: Ranges(m.prefixes) for crawler, m in methods.items() if m.prefixes}
    seen = {
        (crawler, text): (crawler in spoken and ip in spoken[crawler])
        or any(ip in held[name] for name in methods[crawler].lists if name in held)
        for (crawler, text), ip in asked.items()
    }
    names = _ask({(ip, methods[c].names) for (c, ip), hit in seen.items() if not hit and methods[c].names})
    since = (timezone.now() - KEPT).timestamp()
    return [_state(r, seen, names, methods, current, since) for r in requests]


def _state(
    r: Request,
    seen: dict[tuple[str, str], bool],
    names: dict[tuple[str, tuple[str, ...]], bool | None],
    methods: dict[str, Method],
    current: set[str],
    since: float,
) -> str:
    hit = seen.get((r.crawler, r.ip))
    if hit is None:
        return Check.NONE
    method = methods[r.crawler]
    named = names.get((r.ip, method.names)) if method.names else False
    if hit or named:
        return Check.VERIFIED
    # Only when everything the maker offers was asked, and says who isn't its crawler as well.
    sure = method.complete and named is False and current.issuperset(method.lists)
    return Check.FAILED if sure and r.at >= since else Check.NONE
