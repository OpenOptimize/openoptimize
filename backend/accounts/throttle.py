"""Slows down password guessing at sign-in. See docs/decisions/0014.

Each attempt is written down before the password is checked, so a burst of
requests sent at once cannot get more guesses than the limit. A sign-in that
works takes its own rows back out.
"""

from __future__ import annotations

import hashlib
import ipaddress
import math
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.http import HttpRequest
from django.utils import timezone

from .models import SignInAttempt

# First half of the advisory lock that makes count-then-record one step per key.
_LOCK_SPACE = 7_061_002


@dataclass(frozen=True)
class Attempt:
    """One sign-in attempt that was let through, and the rows that record it."""

    email_key: str
    address_key: str
    address_row: int

    def succeeded(self) -> None:
        """Forget this person's failures. Others at the same address keep theirs, so one
        working account cannot be used to reset the count for guesses at another."""
        SignInAttempt.objects.filter(key=self.email_key).delete()
        SignInAttempt.objects.filter(id=self.address_row).delete()


class TooManyAttempts(Exception):
    def __init__(self, seconds: float) -> None:
        self.minutes = max(1, math.ceil(seconds / 60))
        super().__init__(self.message)

    @property
    def message(self) -> str:
        unit = "minute" if self.minutes == 1 else "minutes"
        return f"Too many sign-in attempts. Try again in {self.minutes} {unit}."


def client_address(request: HttpRequest) -> str:
    """The address the request came from, as far as it can be trusted.

    X-Forwarded-For is written by whoever sends the request, so it is read only when
    the install says how many proxies of its own sit in front and the request came
    from where those proxies connect from, and then only the entry the outermost of
    those proxies added.
    """
    address = request.META.get("REMOTE_ADDR", "")
    hops = settings.TRUSTED_PROXIES
    if hops > 0 and _from_proxy(address):
        forwarded = [part.strip() for part in request.headers.get("X-Forwarded-For", "").split(",")]
        forwarded = [part for part in forwarded if part]
        if len(forwarded) >= hops:
            address = forwarded[-hops]
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return "unknown"
    if ip.version == 6:
        if ip.ipv4_mapped:
            return str(ip.ipv4_mapped)
        # One home or office holds a whole /64, so a single address means little.
        return str(ipaddress.ip_network((int(ip) >> 64 << 64, 64)))
    return str(ip)


def _from_proxy(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return any(
        ip in ipaddress.ip_network(network, strict=False) for network in settings.TRUSTED_PROXY_NETWORKS
    )


def _email_key(email: str) -> str:
    # Hashed: people type all sorts into the email box, passwords included.
    return "email:" + hashlib.sha256(email.encode()).hexdigest()


def _wait(key: str, limit: int, now, window: timedelta | None = None) -> float:
    """Seconds until this key may try again, or 0 if it may try now."""
    since = now - (window or timedelta(minutes=settings.SIGN_IN_WINDOW_MINUTES))
    recent = list(
        SignInAttempt.objects.filter(key=key, at__gt=since)
        .order_by("-at")
        .values_list("at", flat=True)[:limit]
    )
    if len(recent) < limit:
        return 0
    # Room opens when the oldest of the last `limit` attempts leaves the window.
    return (recent[-1] - since).total_seconds()


def begin(request: HttpRequest, email: str) -> Attempt:
    """Record an attempt for this email and this address, or refuse it.

    Call before checking the password. The answer does not depend on whether the
    email belongs to an account.
    """
    email_key = _email_key(email)
    address_key = "address:" + client_address(request)
    now = timezone.now()
    with transaction.atomic():
        with connection.cursor() as cursor:
            for key in (email_key, address_key):
                cursor.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", [_LOCK_SPACE, key])
        wait = max(
            _wait(email_key, settings.SIGN_IN_ATTEMPTS_PER_EMAIL, now),
            _wait(address_key, settings.SIGN_IN_ATTEMPTS_PER_ADDRESS, now),
        )
        if wait > 0:
            raise TooManyAttempts(wait)
        SignInAttempt.objects.filter(
            at__lte=now - timedelta(minutes=settings.SIGN_IN_WINDOW_MINUTES)
        ).delete()
        SignInAttempt.objects.create(key=email_key, at=now)
        row = SignInAttempt.objects.create(key=address_key, at=now)
    return Attempt(email_key, address_key, row.id)


def take(limits: dict[str, tuple[int, timedelta]]) -> bool:
    """Count one more against each of these keys, or against none when any is at its limit. For things
    other than signing in, in windows no longer than that one's. Never inside a transaction: what is
    counted has to be there for the next request at once."""
    now = timezone.now()
    with transaction.atomic(durable=True):
        with connection.cursor() as cursor:
            for key in sorted(limits):
                cursor.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", [_LOCK_SPACE, key])
        if any(_wait(key, limit, now, window) > 0 for key, (limit, window) in limits.items()):
            return False
        for key, (_, window) in limits.items():
            # A sign-in clears old rows too, in an order of its own: never wait for one it is deleting.
            old = SignInAttempt.objects.filter(key=key, at__lte=now - window)
            ids = list(old.select_for_update(skip_locked=True).values_list("id", flat=True))
            SignInAttempt.objects.filter(id__in=ids).delete()
        SignInAttempt.objects.bulk_create(SignInAttempt(key=key, at=now) for key in limits)
    return True
