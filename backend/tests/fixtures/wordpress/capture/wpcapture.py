"""Throwaway helpers for the #260 WordPress spike. Not product code.

Records each request and response against the local spike WordPress and
writes it as a fixture with every secret replaced by a placeholder, so the
files can be committed and replayed by tests without a network.
"""

from __future__ import annotations

import base64
import http.cookiejar
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

SITE = os.environ.get("WP_SITE", "http://localhost:8260")
OUT = Path(__file__).resolve().parent.parent / "captured"

# The REST root lists every route (close to 1 MB with SEO plugins); these are
# the fields discovery needs.
ROOT_FIELDS = "_fields=name,description,url,home,gmt_offset,timezone_string,namespaces,authentication"

KEEP_RESPONSE_HEADERS = {
    "allow",
    "content-type",
    "link",
    "location",
    "www-authenticate",
    "x-wp-total",
    "x-wp-totalpages",
}

# Values learned during a run that must never reach a fixture.
_secrets: dict[str, str] = {}


def secret(value: str, placeholder: str) -> str:
    """Remember a secret so every later fixture replaces it."""
    if value:
        _secrets[value] = placeholder
        # Application passwords are shown in groups of four with spaces and
        # accepted without them, so hide both spellings.
        _secrets[value.replace(" ", "")] = placeholder
    return value


def scrub(text: str) -> str:
    for value in sorted(_secrets, key=len, reverse=True):
        text = text.replace(value, _secrets[value])
    # JSON inside a JSON string (plugin schema markup) escapes slashes twice.
    text = text.replace(SITE.replace("/", "\\\\/"), "{{SITE}}")
    text = text.replace(SITE.replace("/", "\\/"), "{{SITE}}")
    text = text.replace(SITE, "{{SITE}}")
    text = text.replace(urllib.parse.quote(SITE, safe=""), "{{SITE_URLENCODED}}")
    text = re.sub(r"(_wpnonce[\"']?\s*(?:value=|=|:)\s*[\"']?)[0-9a-f]{10}", r"\1{{NONCE}}", text)
    text = re.sub(r"(\"nonce\"\s*:\s*\")[0-9a-f]{10}", r"\1{{NONCE}}", text)
    text = re.sub(r"(wpApiSettings[^;]*?nonce[^:]*:\s*\")[0-9a-f]{10}", r"\1{{NONCE}}", text)
    text = re.sub(r"wordpress_(?:logged_in_|sec_|test_cookie)?[0-9a-f]*=[^;\s\"]*", "{{COOKIE}}", text)
    return text


COMPOSE_DIR = Path(__file__).resolve().parent.parent


def wp(*args: str) -> str:
    """Run WP-CLI in the spike's throwaway container."""
    done = subprocess.run(
        ["docker", "compose", "run", "--rm", "-q", "cli", *args],
        cwd=COMPOSE_DIR,
        capture_output=True,
        text=True,
    )
    if done.returncode != 0:
        raise RuntimeError(done.stderr or done.stdout)
    # SEOPress sends WP-CLI's output to stderr, so fall back to it.
    return (done.stdout or done.stderr).strip()


def app_password(user: str, name: str = "OpenOptimize spike") -> str:
    """Make a fresh application password for a local spike user."""
    value = wp("user", "application-password", "create", user, name, "--porcelain")
    return secret(value, "{{APP_PASSWORD}}")


def basic(user: str, app_password: str) -> str:
    token = base64.b64encode(f"{user}:{app_password}".encode()).decode()
    secret(token, "{{BASIC_AUTH}}")
    return f"Basic {token}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class Client:
    def __init__(self, auth: str | None = None, cookies: bool = False) -> None:
        handlers: list[Any] = [_NoRedirect()]
        self.jar = http.cookiejar.CookieJar() if cookies else None
        if self.jar is not None:
            handlers.append(urllib.request.HTTPCookieProcessor(self.jar))
        self.opener = urllib.request.build_opener(*handlers)
        self.auth = auth

    def send(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        form: dict[str, str] | None = None,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        auth: str | None | bool = True,
    ) -> dict[str, Any]:
        url = path if path.startswith("http") else SITE + path
        hdrs = dict(headers or {})
        body = data
        if json_body is not None:
            body = json.dumps(json_body).encode()
            hdrs["Content-Type"] = "application/json"
        elif form is not None:
            body = urllib.parse.urlencode(form).encode()
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        use_auth = self.auth if auth is True else (auth or None)
        if use_auth:
            hdrs["Authorization"] = use_auth
        req = urllib.request.Request(url, data=body, method=method, headers=hdrs)
        try:
            resp = self.opener.open(req, timeout=60)
            status, rh, raw = resp.status, resp.headers, resp.read()
        except urllib.error.HTTPError as err:
            status, rh, raw = err.code, err.headers, err.read()
        # The cookie jar adds its header to the request itself, not to hdrs.
        if req.has_header("Cookie"):
            hdrs["Cookie"] = req.get_header("Cookie")
        text = raw.decode("utf-8", "replace")
        try:
            parsed: Any = json.loads(text)
        except ValueError:
            parsed = None
        return {
            "request": {
                "method": method,
                "url": url,
                "headers": hdrs,
                "json": json_body,
                "form": form,
                "bytes": len(data) if data is not None else None,
            },
            "response": {
                "status": status,
                "headers": {
                    k: ", ".join(rh.get_all(k) or [])
                    for k in sorted({k.lower() for k in rh} & KEEP_RESPONSE_HEADERS)
                },
                "set_cookie": bool(rh.get_all("Set-Cookie")),
                "json": parsed,
                "text": None if parsed is not None else text,
            },
        }


def scrub_all(value: Any) -> Any:
    """Scrub every string inside a fixture, before it's written as JSON."""
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, list):
        return [scrub_all(v) for v in value]
    if isinstance(value, dict):
        return {scrub(k): scrub_all(v) for k, v in value.items()}
    return value


def save(
    group: str,
    name: str,
    exchange: dict[str, Any],
    note: str,
    text_limit: int = 600,
    **extra: Any,
) -> dict:
    record = {"name": name, "note": note, **extra, **exchange}
    req = record["request"]
    if "Authorization" in req["headers"]:
        auth = req["headers"]["Authorization"]
        req["headers"]["Authorization"] = (
            "Basic {{BASIC_AUTH}}" if auth.startswith("Basic ") else "{{REDACTED}}"
        )
    if "Cookie" in req["headers"]:
        req["headers"]["Cookie"] = "{{COOKIE}}"
    for key in ("json", "form", "bytes"):
        if req.get(key) is None:
            req.pop(key, None)
    text = record["response"].pop("text")
    if text is not None:
        # WordPress's own stylesheets and scripts are GPL and say nothing about
        # the behaviour being recorded, so they never reach a fixture. Scrub
        # before cutting the text short, so a secret is never cut in half.
        text = re.sub(r"(?is)<(style|script)\b[^>]*>.*?</\1>", r"<\1>[removed]</\1>", text)
        text = scrub(text)
        if len(text) > text_limit:
            text = text[:text_limit] + f"...[{len(text) - text_limit} more characters not kept]"
        record["response"]["text"] = text
    else:
        record["response"].pop("text", None)
    out = scrub(json.dumps(scrub_all(record), indent=2, ensure_ascii=False, sort_keys=False))
    path = OUT / group / f"{name}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(out + "\n")
    status = exchange["response"]["status"]
    print(f"{group}/{name}: {status}")
    return exchange
