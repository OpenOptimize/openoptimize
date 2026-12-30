"""The icon beside a website's name: who can have one looked up, what is kept, and how it is sent.
See docs/decisions/0098. Google is always a stand-in here; the network is refused (conftest.py)."""

import io
import uuid
from datetime import timedelta

import httpx
import pytest
from django.test import Client
from django.utils import timezone
from PIL import Image

from accounts.models import BriefAssignment, Workspace, WorkspaceAccess
from briefs import jobs
from briefs.models import Brief, Job
from sites import icons
from sites.models import SiteIcon

from .helpers import member_of, send
from .test_shared_links import make_link
from .test_site_icon_pictures import drawn
from .test_sites import make, place  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)


class Google:
    """Stands in for the icon service, and notes what it was asked."""

    def __init__(self) -> None:
        self.asked: list[httpx.URL] = []
        self.answers: dict[str, httpx.Response | Exception] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.asked.append(request.url)
        answer = self.answers.get(httpx.URL(request.url.params["url"]).host)
        if isinstance(answer, Exception):
            raise answer
        # What it does for a site it does not know: a 404 with a globe in it.
        answer = answer or httpx.Response(404, content=drawn())

        # Sent as it would arrive, a piece at a time.
        async def pieces():
            yield answer.content

        return httpx.Response(answer.status_code, content=pieces())

    @property
    def hosts(self) -> list[str]:
        return sorted(url.params["url"].removeprefix("http://") for url in self.asked)


@pytest.fixture
def google(monkeypatch) -> Google:
    fake, real = Google(), httpx.AsyncClient
    monkeypatch.setattr(
        icons.httpx, "AsyncClient", lambda **options: real(transport=httpx.MockTransport(fake), **options)
    )
    return fake


def listing(brief_id: str, *urls: str, **data) -> None:
    Brief.objects.filter(id=brief_id).update(
        status=Brief.Status.READY, data={"competitors": [{"url": url} for url in urls], **data}
    )


def work() -> None:
    while jobs.run_next(jobs.ICON_KINDS):
        pass


def ask(client: Client, brief_id: str) -> dict:
    response = client.get(f"/api/briefs/{brief_id}/site-icons")
    assert response.status_code == 200, response.content
    return response.json()


@pytest.fixture
def brief(owner) -> str:
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()["id"]
    listing(made, "https://www.example.com/a", "https://example.org/b")
    return made


# --- looking up and keeping ----------------------------------------------------------


def test_a_brief_shows_icons_once_the_worker_has_looked_them_up(owner, brief, google):
    google.answers["example.com"] = httpx.Response(200, content=drawn())

    # The request itself asks nothing of Google, so a slow answer never holds a screen.
    assert ask(owner, brief) == {"icons": {}, "waiting": True}
    assert google.asked == []
    work()
    got = ask(owner, brief)

    assert list(got["icons"]) == ["example.com"] and got["waiting"] is False
    assert google.hosts == ["example.com", "example.org"]
    # Always the one address. The site is only a value in it.
    assert {(u.scheme, u.host, u.path) for u in google.asked} == {("https", "t1.gstatic.com", "/faviconV2")}

    image = Client().get(got["icons"]["example.com"])
    assert image.status_code == 200
    assert image["Content-Type"] == "image/png"
    assert image["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'none'" in image["Content-Security-Policy"]
    assert image["Cache-Control"] == "public, max-age=31536000, immutable"
    assert Image.open(io.BytesIO(image.content)).format == "PNG"


def test_a_site_is_looked_up_once_for_everyone(owner, brief, google):
    ask(owner, brief)
    # A second screen, before the worker has got to it, sends nothing more.
    assert ask(owner, brief) == {"icons": {}, "waiting": True}
    assert Job.objects.filter(kind=icons.JOB_KIND).count() == 1
    work()
    another = make_link(owner, keyword="rye bread")["brief"]
    listing(another, "https://example.com/other")
    ask(owner, another)
    work()
    assert google.hosts == ["example.com", "example.org"]


def test_the_pages_found_and_the_pages_answers_cited_count_too(owner, brief, google):
    listing(
        brief,
        "https://example.com/a",
        ai={"samples": [{"citations": [{"url": "https://cited.example.net/x"}, {"url": None}]}]},
    )
    Brief.objects.filter(id=brief).update(found=[{"url": "https://found.example.net/y"}])
    ask(owner, brief)
    work()
    assert google.hosts == ["cited.example.net", "example.com", "found.example.net"]


def age(host: str, **by) -> None:
    then = timezone.now() - timedelta(**by)
    SiteIcon.objects.filter(host=host).update(asked=then, answered=then)


def test_no_icon_is_remembered_and_asked_again_after_a_while(owner, brief, google):
    listing(brief, "https://example.com/")
    ask(owner, brief)
    work()
    # The globe that came with the 404 is not the site's icon.
    kept = SiteIcon.objects.get(host="example.com")
    assert kept.found is False and kept.data is None and kept.answered

    age("example.com", days=6)
    assert ask(owner, brief) == {"icons": {}, "waiting": False}
    age("example.com", days=8)
    google.answers["example.com"] = httpx.Response(200, content=drawn())
    assert ask(owner, brief)["waiting"] is True
    work()
    assert list(ask(owner, brief)["icons"]) == ["example.com"]


@pytest.mark.parametrize(
    "answer",
    [httpx.ReadTimeout("slow"), httpx.Response(500), httpx.Response(429), httpx.Response(302)],
    ids=["timeout", "error", "too many", "redirect"],
)
def test_a_failed_lookup_keeps_what_there_was_and_is_not_repeated_at_once(owner, brief, google, answer):
    listing(brief, "https://example.com/")
    google.answers["example.com"] = httpx.Response(200, content=drawn())
    ask(owner, brief)
    work()
    before = ask(owner, brief)["icons"]
    age("example.com", days=31)
    google.answers["example.com"] = answer

    ask(owner, brief)
    work()
    assert ask(owner, brief)["icons"] == before
    work()
    assert len(google.asked) == 2


def test_a_changed_icon_gets_a_new_address_and_an_unchanged_one_keeps_its_own(owner, brief, google):
    listing(brief, "https://example.com/")
    google.answers["example.com"] = httpx.Response(200, content=drawn())
    ask(owner, brief)
    work()
    first = ask(owner, brief)["icons"]
    for colour, same in (("red", True), ("blue", False)):
        google.answers["example.com"] = httpx.Response(200, content=drawn(colour=colour))
        age("example.com", days=31)
        ask(owner, brief)
        work()
        assert (ask(owner, brief)["icons"] == first) is same


def test_a_site_nobody_looks_at_is_forgotten(owner, brief, google):
    ask(owner, brief)
    work()
    age("example.com", days=181)
    assert icons.forget in jobs.HOUSEKEEPING
    icons.forget()
    assert list(SiteIcon.objects.values_list("host", flat=True)) == ["example.org"]


def test_an_answer_too_big_is_no_icon(owner, brief, google):
    listing(brief, "https://example.com/")
    google.answers["example.com"] = httpx.Response(200, content=drawn() + b"\0" * icons.MAX_BYTES)
    ask(owner, brief)
    work()
    assert SiteIcon.objects.get().found is False


# --- which sites, and for whom -------------------------------------------------------


def test_only_someone_who_can_see_the_brief_can_have_its_sites_looked_up(
    owner, brief, google, django_user_model
):
    guest = django_user_model.objects.create_user(email="guest@example.com", password="x", name="Guest")
    workspace = Workspace.objects.get()
    membership = member_of(guest, role="guest", organisation_id=workspace.organisation_id)
    WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role="guest")
    outsider = Client()
    outsider.force_login(guest)
    for client, status in ((Client(), 401), (outsider, 404)):
        assert client.get(f"/api/briefs/{brief}/site-icons").status_code == status
    assert Client().get("/api/site-icons").status_code == 401
    # A guest is shown no site, so has none looked up.
    assert outsider.get("/api/site-icons").status_code == 403
    assert not SiteIcon.objects.exists() and not Job.objects.filter(kind=icons.JOB_KIND).exists()


def test_a_share_link_can_have_only_its_own_briefs_sites_looked_up(owner, google):
    link = make_link(owner, can_edit=False)
    listing(link["brief"], "https://example.com/")
    listing(make_link(owner, keyword="rye")["brief"], "https://example.org/")
    # The pages to choose from are not in what a link shows, so neither are their sites.
    choosing = Brief.Status.CHOOSING
    Brief.objects.filter(id=link["brief"]).update(found=[{"url": "https://example.net/"}], status=choosing)
    google.answers["example.com"] = httpx.Response(200, content=drawn())

    reader = Client()
    path = f"/api/shared/{link['token']}/site-icons"
    assert reader.get(path).json() == {"icons": {}, "waiting": True}
    work()
    assert google.hosts == ["example.com"]
    got = reader.get(path).json()
    assert list(got["icons"]) == ["example.com"]
    assert reader.get(got["icons"]["example.com"]).status_code == 200

    # Nor when someone signed in, who does see them, has had them looked up.
    google.answers["example.net"] = httpx.Response(200, content=drawn())
    ask(owner, link["brief"])
    work()
    assert "example.net" in ask(owner, link["brief"])["icons"]
    assert list(reader.get(path).json()["icons"]) == ["example.com"]

    send(owner, "delete", f"/api/links/{link['id']}")
    assert reader.get(path).status_code == 404


def test_a_share_links_icons_have_a_limit_of_their_own(owner, google, settings):
    settings.SHARED_LIMITS = {**settings.SHARED_LIMITS, "read": 1, "icons": 2}
    settings.SHARED_LIMIT_WINDOW_SECONDS = 86_400
    path = f"/api/shared/{make_link(owner, can_edit=False)['token']}"
    reader = Client()
    assert [reader.get(f"{path}/site-icons").status_code for _ in range(3)] == [200, 200, 429]
    assert [reader.get(path).status_code for _ in range(2)] == [200, 429]


def test_no_request_can_name_a_site_of_its_own(owner, brief, google):
    owner.get(f"/api/briefs/{brief}/site-icons?host=evil.example&hosts=evil.example")
    owner.get("/api/site-icons/evil.example")
    owner.get(f"/api/site-icons/{uuid.uuid4()}")
    work()
    assert google.hosts == ["example.com", "example.org"]


def test_the_workspaces_own_sites_have_icons_too(place, google):  # noqa: F811
    make(place["owner"], "Example", home="https://www.example.com/au/")
    google.answers["example.com"] = httpx.Response(200, content=drawn())
    assert place["owner"].get("/api/site-icons").json()["waiting"] is True
    work()
    assert list(place["owner"].get("/api/site-icons").json()["icons"]) == ["example.com"]


def test_a_briefs_own_site_has_its_icon_there_but_not_for_a_guest(place, google, django_user_model):  # noqa: F811
    owner = place["owner"]
    site = make(owner, "Example", home="https://www.example.com/au/")
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()["id"]
    Brief.objects.filter(id=made).update(status=Brief.Status.READY, data={"competitors": []}, site=site["id"])
    google.answers["example.com"] = httpx.Response(200, content=drawn())
    assert ask(owner, made)["waiting"] is True
    work()
    assert list(ask(owner, made)["icons"]) == ["example.com"]

    user = django_user_model.objects.create_user(email="guest@example.net", password="x", name="Guest")
    workspace = Brief.objects.get(id=made).workspace
    membership = member_of(user, role="guest", organisation_id=workspace.organisation_id)
    WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role="guest")
    BriefAssignment.objects.create(workspace=workspace, brief_id=made, membership=membership)
    guest = Client()
    guest.force_login(user)
    assert ask(guest, made) == {"icons": {}, "waiting": False}


def test_a_workspace_can_have_only_so_many_looked_up_in_an_hour(owner, brief, google, monkeypatch):
    monkeypatch.setattr(icons, "MAX_AN_HOUR", 3)
    listing(brief, *(f"https://s{n}.example.com/" for n in range(5)))
    ask(owner, brief)
    ask(owner, brief)
    work()
    assert len(google.asked) == 3
    Job.objects.filter(kind=icons.JOB_KIND).update(created=timezone.now() - timedelta(hours=2))
    ask(owner, brief)
    work()
    assert len(google.asked) == 5


def test_an_installation_can_turn_the_lookups_off(owner, brief, google, settings):
    ask(owner, brief)
    settings.SITE_ICONS = False
    # One already on its way to the worker is not sent either.
    work()
    assert ask(owner, brief) == {"icons": {}, "waiting": False}
    assert google.asked == []


def test_one_bad_lookup_does_not_lose_the_others(owner, brief, google):
    google.answers["example.com"] = httpx.Response(200, content=drawn())
    google.answers["example.org"] = httpx.ConnectError("down")
    ask(owner, brief)
    work()
    assert list(ask(owner, brief)["icons"]) == ["example.com"]
    assert Job.objects.get(kind=icons.JOB_KIND).status == Job.Status.DONE
