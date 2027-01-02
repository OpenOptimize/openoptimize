"""Whether a request may see what a link shows. See docs/decisions/0232.

The order matters, and is the one links to briefs use (decision 0031): find the link by its hash,
count the request, then its password, and only then read anything it shows. A link that doesn't
exist, has been ended or has run out all answer the same."""

from __future__ import annotations

import hashlib
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db.models import F, Q
from django.http import HttpRequest, HttpResponse
from django.utils import timezone
from ninja.errors import HttpError

from briefs import limits, linktokens

from .models import SiteLink

GONE = "This link is no longer active"
LOCKED = "Enter the password for this link."
WRONG = "That isn’t the password."
COOKIE = "oo_view"
SALT = "sharing.gate"
REMEMBERED = timedelta(days=7)


def link_for(request: HttpRequest, token: str, kind: str) -> SiteLink:
    """The link, with this request counted against it. One without the password is counted apart, so
    nobody who hasn't it can use up the requests of those who have."""
    link = _find(request, token)
    limits.by_link(link.id, kind if is_open(request, link) else "locked")
    return link


def _find(request: HttpRequest, token: str) -> SiteLink:
    now = timezone.now()
    link = (
        SiteLink.objects.select_related("workspace", "site", "report__site")
        .filter(token_hash=linktokens.hash_token(token), revoked__isnull=True)
        # A row that names another workspace's site opens nothing.
        .filter(Q(ends__isnull=True) | Q(ends__gt=now), site__workspace=F("workspace"))
        # Nor does one that names another site's report.
        .filter(Q(report__isnull=True) | Q(report__site=F("site"), report__workspace=F("workspace")))
        .first()
    )
    if link is None:
        limits.miss(request)
        raise HttpError(404, GONE)
    return link


def is_open(request: HttpRequest, link: SiteLink) -> bool:
    if not link.password:
        return True
    try:
        said = signing.loads(request.COOKIES.get(COOKIE, ""), salt=SALT, max_age=REMEMBERED)
    except signing.BadSignature:
        return False
    return said == _proof(link)


def opened(request: HttpRequest, token: str, kind: str = "figures") -> SiteLink:
    """The link, for a request that may see what it shows, or a refusal."""
    link = link_for(request, token, kind)
    if not is_open(request, link):
        raise HttpError(403, LOCKED)
    now = timezone.now()
    if link.last_used is None or now - link.last_used > timedelta(minutes=1):
        SiteLink.objects.in_workspace(link.workspace).filter(id=link.id).update(last_used=now)
    return link


def unlock(request: HttpRequest, response: HttpResponse, token: str, password: str) -> None:
    """Remember in this browser that the password was given. It is for this link alone, and stops
    counting when the password changes."""
    link = _find(request, token)
    # By address alone: counted by link, anyone could keep out those who have the password.
    limits.unlocking(request, link.id)
    if not link.password:
        return
    limits.password(request, link.id)
    if not link.opens_with(password):
        raise HttpError(403, WRONG)
    limits.password_was_right(request, link.id)
    response.set_cookie(
        COOKIE,
        signing.dumps(_proof(link), salt=SALT),
        max_age=REMEMBERED,
        path=f"/api/view/{token}",
        secure=settings.SESSION_COOKIE_SECURE,
        httponly=True,
        samesite="Strict",
    )


def _proof(link: SiteLink) -> str:
    # Whoever has the cookie can read it, so it holds nothing of the link's.
    return hashlib.sha256(f"{link.id}:{link.password}".encode()).hexdigest()
