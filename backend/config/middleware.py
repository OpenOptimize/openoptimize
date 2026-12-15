"""What the browser is told it may load. See docs/decisions/0024."""

from __future__ import annotations

from collections.abc import Callable

from django.http import HttpRequest, HttpResponse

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


class ContentSecurityPolicy:
    def __init__(self, get_response: Callable[[HttpRequest], HttpResponse]) -> None:
        self.get_response = get_response

    def __call__(self, request: HttpRequest) -> HttpResponse:
        response = self.get_response(request)
        # An uploaded image sets its own, stricter policy.
        response.headers.setdefault("Content-Security-Policy", POLICY)
        return response
