from django.conf import settings
from django.http import FileResponse, Http404, HttpRequest
from django.urls import path, re_path

from briefs.api import api
from publicapi.api import automation, v1


def app_shell(request: HttpRequest, path: str = "") -> FileResponse:
    """Every non-API address is a screen of the single-page app."""
    index = settings.FRONTEND_DIR / "index.html"
    if not index.is_file():
        raise Http404("The frontend has not been built. In development, open the Vite server instead.")
    response = FileResponse(index.open("rb"), content_type="text/html")
    response["Cache-Control"] = "no-cache"
    if path.startswith(("s/", "view/")):
        # A link someone posts in public still has no place in a search engine.
        response["X-Robots-Tag"] = "noindex, nofollow"
    return response


urlpatterns = [
    path("api/v1/", v1.urls),
    path("api/automation/", automation.urls),
    path("api/", api.urls),
    re_path(r"^(?!api/)(?P<path>.*)$", app_shell),
]
