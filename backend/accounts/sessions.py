"""Session handling that survives a workspace delete running at the same moment."""

from __future__ import annotations

from django.conf import settings
from django.contrib.sessions.exceptions import SessionInterrupted
from django.contrib.sessions.middleware import SessionMiddleware as DjangoSessionMiddleware
from django.http import HttpRequest, HttpResponse


class SessionMiddleware(DjangoSessionMiddleware):
    """Django's, except that a session deleted while its request ran signs the browser
    out instead of failing the request.

    Deleting a workspace deletes the sessions of everyone it named (decision 0040). A
    request of theirs already under way, such as signing in again, has done its work
    by then; failing it with an error would say otherwise. The browser is signed out,
    which is what the delete asked for.
    """

    def process_response(self, request: HttpRequest, response: HttpResponse) -> HttpResponse:
        try:
            return super().process_response(request, response)
        except SessionInterrupted:
            response.delete_cookie(
                settings.SESSION_COOKIE_NAME,
                path=settings.SESSION_COOKIE_PATH,
                domain=settings.SESSION_COOKIE_DOMAIN,
                samesite=settings.SESSION_COOKIE_SAMESITE,
            )
            return response
