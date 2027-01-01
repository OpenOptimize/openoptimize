"""Google's OAuth endpoints: asking for access, trading a code or refresh token, and giving
access back. The only module that sends the client secret or a token anywhere.

No error raised here holds what was sent or what Google answered: only which kind of
failure it was. Checked against Google's web server guide and discovery document in
December 2026.
"""

from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx
from django.conf import settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
ISSUER = "https://accounts.google.com"
SEARCH_CONSOLE, ANALYTICS = "search_console", "analytics"
# Each product is connected by itself, and asks to read that and nothing else.
SCOPES = {
    SEARCH_CONSOLE: "https://www.googleapis.com/auth/webmasters.readonly",
    ANALYTICS: "https://www.googleapis.com/auth/analytics.readonly",
}
# To tell several accounts apart: which one it is, and its email address. Google calls `email`
# by its full name when it lists what it granted.
IDENTITY = "openid email"
EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
SUBJECT_MAX, EMAIL_MAX = 255, 320
TIMEOUT = 20


class GoogleError(Exception):
    """Something went wrong at Google. Never carries a token, a code or Google's answer."""


class Unreachable(GoogleError):
    """No useful answer. Trying again later may work."""


class Withdrawn(GoogleError):
    """Google no longer takes this grant. Only connecting again helps."""


class KeysRefused(GoogleError):
    """Google refused this install's client ID or secret."""


class ScopeMissing(GoogleError):
    """The person didn't allow the product on Google's screen."""


@dataclass(frozen=True)
class Grant:
    """What Google gave: the refresh token, and which account it is for."""

    token: str = field(repr=False)
    # Google's own name for the account, which stays when its email address changes.
    subject: str
    # Empty when Google gave none.
    email: str = field(repr=False)


def configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def authorise_url(product: str, state: str, verifier: str, redirect_uri: str) -> str:
    """Google's consent screen. `prompt=consent` because Google sends a refresh token only
    when it asks. Scopes granted before to the same client are not asked to be included."""
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": f"{IDENTITY} {SCOPES[product]}",
        "access_type": "offline",
        "prompt": "select_account consent",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return f"{AUTH_URL}?{urlencode(query)}"


def _post(url: str, data: dict[str, str]) -> tuple[int, dict]:
    # `from None` throughout: httpx's errors hold the request, and the request holds secrets.
    try:
        with httpx.Client(timeout=TIMEOUT, follow_redirects=False) as client:
            response = client.post(url, data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError:
        raise Unreachable from None
    try:
        body = response.json()
    except ValueError:
        body = {}
    return response.status_code, body if isinstance(body, dict) else {}


def _token(product: str, data: dict[str, str]) -> dict:
    status, body = _post(
        TOKEN_URL,
        {
            **data,
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
        },
    )
    if status != 200:
        error = body.get("error")
        if error in ("invalid_client", "deleted_client"):
            raise KeysRefused
        # `unauthorized_client`: the grant was made with another client ID.
        if error in ("invalid_grant", "unauthorized_client"):
            raise Withdrawn
        raise Unreachable
    if not isinstance(body.get("access_token"), str) or not body["access_token"]:
        raise Unreachable
    # Google always lists what it granted. A refresh may leave it out, never a new grant.
    if "scope" in body or data["grant_type"] == "authorization_code":
        granted = body.get("scope")
        if not isinstance(granted, str) or SCOPES[product] not in granted.split():
            raise ScopeMissing
    return body


def _account(id_token: object) -> tuple[str, str]:
    """Which account an ID token names, and its email address. Its signature isn't checked, as
    Google advises for one that came straight from Google: this is its own answer over TLS."""
    try:
        middle = id_token.split(".")[1] if isinstance(id_token, str) else ""
        said = json.loads(base64.urlsafe_b64decode(middle + "=" * (-len(middle) % 4)))
    except (IndexError, ValueError):
        raise Unreachable from None
    if (
        not isinstance(said, dict)
        or said.get("aud") != settings.GOOGLE_CLIENT_ID
        or said.get("iss") not in (ISSUER, ISSUER.removeprefix("https://"))
    ):
        raise Unreachable
    subject, email = _text(said.get("sub"), SUBJECT_MAX), _text(said.get("email"), EMAIL_MAX)
    if not subject:
        raise Unreachable
    return subject, email


def _text(value: object, most: int) -> str:
    return value if isinstance(value, str) and len(value) <= most and "\0" not in value else ""


def trade_code(product: str, code: str, verifier: str, redirect_uri: str) -> Grant:
    """The grant for a code Google has just sent someone back with."""
    body = _token(
        product,
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
        },
    )
    token = body.get("refresh_token")
    if not isinstance(token, str) or not token:
        raise Unreachable
    return Grant(token, *_account(body.get("id_token")))


def fresh_access(product: str, refresh_token: str) -> str:
    """An access token that works for about an hour. Never stored."""
    try:
        asked = {"grant_type": "refresh_token", "refresh_token": refresh_token}
        return _token(product, asked)["access_token"]
    except ScopeMissing:
        raise Withdrawn from None


def revoke(token: str) -> bool:
    """Give the grant back. True when Google no longer honors it."""
    try:
        status, body = _post(REVOKE_URL, {"token": token})
    except Unreachable:
        return False
    return status == 200 or (status == 400 and body.get("error") == "invalid_token")
