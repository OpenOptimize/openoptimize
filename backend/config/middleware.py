"""Response headers for browser security and the Google Docs sidebar. See docs/decisions/0024 and 0028."""

from __future__ import annotations

import re
from collections.abc import Callable

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers

# Scripts come from this install only, so text that reaches a page cannot run as
# code. Images are open: a draft may show a picture from any site. Styles allow
# inline ones because the editor sets sizes and alignment that way.
POLICY = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self'",
        "style-src 'self' 'unsafe-inline'",
        "img-src * data: blob:",
        # The Word export reads a draft's pictures, wherever they are kept.
        "connect-src 'self' https: http:",
        "worker-src 'self'",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)

# The sandbox Apps Script serves an HtmlService sidebar from:
# https://n-<id of the script>-<digit>lu-script.googleusercontent.com. Other hosts under
# googleusercontent.com hold other people's content, so they are not allowed.
APPS_SCRIPT_ORIGIN = re.compile(r"^https://n-[a-z0-9]+-[0-9]+lu-script\.googleusercontent\.com$")
SHARED_CORS_PATH = re.compile(r"^/api/shared/[^/]+(?:/draft)?$")
SHARED_PATH_PREFIX = "/api/shared/"


def addon_origin_allowed(origin: str) -> bool:
    if origin in settings.ADDON_CORS_ORIGINS:
        return True
    return settings.ADDON_APPS_SCRIPT_ORIGINS and bool(APPS_SCRIPT_ORIGIN.match(origin))


class ContentSecurityPolicy:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        # An uploaded image sets its own, stricter policy.
        response.headers.setdefault("Content-Security-Policy", POLICY)
        return response


class SharedLinkCors:
    """Allow the Google Docs sidebar to read and save a shared brief without cookies."""

    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self._respond(request)
        if request.path.startswith(SHARED_PATH_PREFIX):
            # A shared brief must not outlive its link in a browser or proxy cache. An image
            # response sets its own policy first and keeps it.
            response.headers.setdefault("Cache-Control", "private, no-store")
        if SHARED_CORS_PATH.match(request.path):
            # Whether the origin was allowed, refused or missing, a cache must not hand
            # one caller's answer to another.
            patch_vary_headers(response, ("Origin",))
        return response

    def _respond(self, request: HttpRequest) -> HttpResponse:
        origin = request.headers.get("Origin")
        if not origin or not SHARED_CORS_PATH.match(request.path):
            return self.get_response(request)

        if request.method == "OPTIONS":
            if not addon_origin_allowed(origin):
                response = HttpResponse(status=403)
                patch_vary_headers(response, ("Origin",))
                return response
            response = HttpResponse(status=204)
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Methods"] = "GET, PUT, OPTIONS"
            response.headers["Access-Control-Allow-Headers"] = "Content-Type"
            response.headers["Access-Control-Max-Age"] = "600"
            patch_vary_headers(
                response,
                (
                    "Origin",
                    "Access-Control-Request-Method",
                    "Access-Control-Request-Headers",
                    "Access-Control-Request-Private-Network",
                ),
            )
            if (
                settings.ADDON_PRIVATE_NETWORK
                and request.headers.get("Access-Control-Request-Private-Network") == "true"
            ):
                response.headers["Access-Control-Allow-Private-Network"] = "true"
            return response

        response = self.get_response(request)
        if addon_origin_allowed(origin):
            response.headers["Access-Control-Allow-Origin"] = origin
            # So the sidebar can read how long to wait after a 429.
            response.headers["Access-Control-Expose-Headers"] = "Retry-After"
            patch_vary_headers(response, ("Origin",))
        return response
