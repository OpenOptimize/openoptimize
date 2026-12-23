"""Google's OAuth endpoints: asking for access, trading a code or refresh token, and giving
access back. The only module that sends the client secret or a token anywhere.

No error raised here holds what was sent or what Google answered: only which kind of
failure it was. Checked against Google's web server guide and discovery document in
December 2026.
"""

from __future__ import annotations

import base64
import hashlib
from urllib.parse import urlencode

import httpx
from django.conf import settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
ISSUER = "https://accounts.google.com"
# Read-only Search Console, and nothing else.
SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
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
    """The person didn't allow Search Console on Google's screen."""


def configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def authorise_url(state: str, verifier: str, redirect_uri: str) -> str:
    """Google's consent screen. `prompt=consent` because Google sends a refresh token only
    when it asks. Scopes granted before to the same client are not asked to be included."""
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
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


def _token(data: dict[str, str]) -> dict:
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
        if not isinstance(granted, str) or SCOPE not in granted.split():
            raise ScopeMissing
    return body


def trade_code(code: str, verifier: str, redirect_uri: str) -> str:
    """The refresh token for a code Google has just sent someone back with."""
    body = _token(
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect_uri,
        }
    )
    token = body.get("refresh_token")
    if not isinstance(token, str) or not token:
        raise Unreachable
    return token


def fresh_access(refresh_token: str) -> str:
    """An access token that works for about an hour. Never stored."""
    try:
        return _token({"grant_type": "refresh_token", "refresh_token": refresh_token})["access_token"]
    except ScopeMissing:
        raise Withdrawn from None


def revoke(token: str) -> bool:
    """Give the grant back. True when Google no longer honours it."""
    try:
        status, body = _post(REVOKE_URL, {"token": token})
    except Unreachable:
        return False
    return status == 200 or (status == 400 and body.get("error") == "invalid_token")
