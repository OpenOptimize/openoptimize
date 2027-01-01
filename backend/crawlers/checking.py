"""Whether a request is from the crawler it says it is, by the way its maker gives. See
docs/decisions/0186.

Done by the job that counts, before its transaction, as it asks other servers: a maker's list of
ranges, read once a day while something needs it, and the DNS. The address is not kept after.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import timedelta
from fnmatch import fnmatchcase
from ipaddress import IPv4Address, IPv6Address

from django.db.models import Q
from django.utils import timezone

from engine.fetch import is_public, read_site_file

from . import ranges
from .models import Check, RangeList
from .ranges import Method, Ranges
from .taking import Request

log = logging.getLogger(__name__)

FRESH = timedelta(days=1)
TRY_AGAIN = timedelta(hours=1)
# A maker may use an address this soon after putting it in its list. An address that isn't in one
# read longer before the request than this proves nothing until the list is read again.
SETTLED = timedelta(hours=1)
# How long before this install first read a list the list is taken to have been the same.
SAME_BEFORE = timedelta(days=1)
# A list not read for longer than this may have had others in between, so what it speaks for starts again.
GAP = timedelta(days=2)
# How long a range that has left a list still counts, and how old a request can be for its address
# not being in the list to mean anything: makers move their crawlers, and publish only today's.
KEPT = timedelta(days=30)
LIST_MAX_BYTES = 5_000_000
# For everything one batch has to ask the DNS. Whatever isn't answered by then can't be checked.
DNS_SECONDS = 20
# For all the lists a batch needs that are due, read side by side.
LISTS_SECONDS = 45
# With less than this left, none is tried: it would rest for an hour without having had a chance.
LISTS_LEAST = 5
DNS_KEPT_SECONDS = 3600
# How long an address whose name server didn't answer is left alone.
DNS_REST_SECONDS = 600
DNS_KEPT = 20_000

type Address = IPv4Address | IPv6Address

_LISTS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="crawler-lists")
_POOL = ThreadPoolExecutor(max_workers=64, thread_name_prefix="crawler-dns")
# What the DNS said lately, in memory only: a crawler asks for many pages from one address.
_answers: dict[tuple[str, tuple[str, ...]], tuple[float, bool | None]] = {}
_answering = threading.Lock()


# --- lists -----------------------------------------------------------------------------------


def _read(name: str) -> list[str] | None:
    address, _, part = ranges.address_of(name).partition("#")
    try:
        body, _final, _type = read_site_file(address, limit=LIST_MAX_BYTES)
        return ranges.parse(body, part)
    except Exception as e:
        # Whatever is wrong with one, the others read beside it are still kept.
        log.warning("Could not read the crawler ranges at %s: %s", address, type(e).__name__)
        return None


def refresh(names: Iterable[str], fresh: timedelta = FRESH, seconds: float = LISTS_SECONDS) -> None:
    """Read again any of these lists that is due. One that can't be read keeps what it had."""
    if seconds < LISTS_LEAST:
        return
    names = set(names)
    now = timezone.now()
    RangeList.objects.bulk_create([RangeList(name=n) for n in sorted(names)], ignore_conflicts=True)
    due = Q(read_at=None) | Q(read_at__lt=now - fresh)
    rested = Q(tried_at=None) | Q(tried_at__lt=now - TRY_AGAIN)
    wanted = RangeList.objects.filter(due, rested, name__in=names).values_list("name", flat=True)
    # Claimed first, so two workers don't both ask.
    mine = [name for name in wanted if RangeList.objects.filter(due, rested, name=name).update(tried_at=now)]
    reading = {_LISTS.submit(_read, name): name for name in mine}
    done, late = wait(reading, timeout=seconds)
    for future in late:
        future.cancel()
        log.warning("The crawler ranges at %s took too long", ranges.address_of(reading[future]))
    for future in done:
        name, found = reading[future], future.result()
        if found is None:
            continue
        today, oldest = now.date().isoformat(), (now - KEPT).date().isoformat()
        row = RangeList.objects.get(name=name)
        watched = row.read_at is not None and row.read_at >= now - GAP
        entries = {r: seen for r, seen in row.entries.items() if seen >= oldest} | dict.fromkeys(found, today)
        RangeList.objects.filter(name=name).update(
            entries=entries, read_at=now, first_read_at=row.first_read_at if watched else now
        )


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
        # Only its own kind: asked for both, the resolver says nothing of one that couldn't be found out.
        kind = socket.AF_INET6 if ranges.plain(ip).version == 6 else socket.AF_INET
        try:
            back = {ranges.plain(str(info[4][0])) for info in socket.getaddrinfo(host, None, kind)}
        except socket.gaierror as e:
            sure = sure and e.errno in _NO_ADDRESS
            continue
        except (OSError, UnicodeError):
            sure = False
            continue
        if ranges.plain(ip) in back:
            return True
    return False if sure else None


def _remembered(ip: str, masks: tuple[str, ...]) -> bool | None:
    """Ask, and remember the answer even when it comes too late for the batch that wanted it."""
    try:
        said = _named(ip, masks)
    except Exception as e:
        log.warning("Could not ask the DNS about a crawler: %s", type(e).__name__)
        said = None
    with _answering:
        if len(_answers) >= DNS_KEPT:
            _answers.clear()
        kept = DNS_REST_SECONDS if said is None else DNS_KEPT_SECONDS
        _answers[ip, masks] = (time.monotonic() + kept, said)
    return said


def forget_answers() -> None:
    """Drop the addresses whose time is up."""
    now = time.monotonic()
    with _answering:
        for key in [key for key, (until, _said) in _answers.items() if until <= now]:
            del _answers[key]


def _ask(wanted: Iterable[tuple[str, tuple[str, ...]]]) -> dict[tuple[str, tuple[str, ...]], bool | None]:
    """In this order, so that it is the last ones there is no time for."""
    forget_answers()
    with _answering:
        found = {key: _answers[key][1] for key in wanted if key in _answers}
    asked = {_POOL.submit(_remembered, *key): key for key in wanted if key not in found}
    done, late = wait(asked, timeout=DNS_SECONDS)
    for future in late:
        future.cancel()
    return found | {asked[future]: future.result() for future in done}


# --- one batch -------------------------------------------------------------------------------


class _List(Ranges):
    """A list as this install holds it, and the times it speaks for."""

    def __init__(self, row: RangeList) -> None:
        super().__init__(row.entries)
        self.since = ((row.first_read_at or row.read_at) - SAME_BEFORE).timestamp()
        self.until = (row.read_at + SETTLED).timestamp()


def _lists(names: set[str]) -> dict[str, _List]:
    return {row.name: _List(row) for row in RangeList.objects.filter(name__in=names).exclude(read_at=None)}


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
    until = time.monotonic() + LISTS_SECONDS
    refresh(needed)
    held = _lists(needed)
    spoken = {crawler: Ranges(m.prefixes) for crawler, m in methods.items() if m.prefixes}

    def look() -> dict[tuple[str, str], bool]:
        return {
            (crawler, text): (crawler in spoken and ip in spoken[crawler])
            or any(ip in held[name] for name in methods[crawler].lists if name in held)
            for (crawler, text), ip in asked.items()
        }

    seen = look()
    # Before anyone is called a fake: the list as it is now, if it was read before they came.
    behind = {
        name
        for r in requests
        if seen.get((r.crawler, r.ip)) is False and methods[r.crawler].complete
        for name in methods[r.crawler].lists
        if name in held and r.at > held[name].until
    }
    if behind:
        refresh(behind, SETTLED, until - time.monotonic())
        held |= _lists(behind)
        seen = look()
    # The busiest first. A crawler asks for many pages, and one of many made-up addresses for few.
    often = Counter(
        (r.ip, methods[r.crawler].names) for r in requests if seen.get((r.crawler, r.ip)) is False
    )
    names = _ask([key for key, _n in often.most_common() if key[1]])
    now = timezone.now()
    since = (now - KEPT).timestamp()
    return [_state(r, seen, names, methods, held, since, now.timestamp()) for r in requests]


def _state(
    r: Request,
    seen: dict[tuple[str, str], bool],
    names: dict[tuple[str, tuple[str, ...]], bool | None],
    methods: dict[str, Method],
    held: dict[str, _List],
    since: float,
    now: float,
) -> str:
    hit = seen.get((r.crawler, r.ip))
    if hit is None:
        return Check.NONE
    method = methods[r.crawler]
    named = names.get((r.ip, method.names)) if method.names else False
    if hit or named:
        return Check.VERIFIED
    # Only when everything the maker offers was asked, and says who isn't its crawler as well.
    # A clock that is fast is no reason to wait for a later list.
    at = min(r.at, now)
    spoke = all(name in held and held[name].since <= at <= held[name].until for name in method.lists)
    # The DNS and the docs only ever speak for today.
    spoke = spoke and at >= (since if method.lists else now - SAME_BEFORE.total_seconds())
    return Check.FAILED if method.complete and named is False and spoke else Check.NONE
