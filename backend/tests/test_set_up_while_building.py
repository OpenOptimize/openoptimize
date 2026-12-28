"""What people set on a brief while the worker builds it (decision 0100)."""

import pytest
from django.core.management import call_command
from django.test import Client

from briefs.models import Brief, Folder
from engine import build as build_mod
from engine import fetch as fetched

from .helpers import send
from .test_api import offline_builder  # noqa: F401 - a fixture, used by name
from .test_engine import _stub_web, _two_searches

MAIN = "how to make sourdough starter"
WORDS = {"type": "doc", "content": [{"type": "paragraph", "content": [{"type": "text", "text": "Short."}]}]}


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("fails", [False, True])
def test_what_is_set_during_a_build_is_kept_however_it_ends(owner, offline_builder, monkeypatch, fails):  # noqa: F811
    brief_id = send(owner, "post", "/api/briefs", {"keyword": MAIN}).json()["id"]
    folder = send(owner, "post", "/api/folders", {"name": "Guides"}).json()["id"]
    building = build_mod.build

    def build(*args, progress, **kwargs):
        # The worker is part way through: it has read the brief, and has not written it.
        progress("Reading mine.example, page 1 of 10")
        path = f"/api/briefs/{brief_id}"
        saved = send(owner, "put", f"{path}/writer-brief", {"doc": WORDS, "revision": 0})
        assert saved.status_code == 200, saved.content
        assert send(owner, "patch", path, {"folder": folder, "target": 85}).status_code == 200
        during = owner.get(path).json()
        # Saving them does not disturb what the build says of itself.
        assert (during["status"], during["progress"]) == ("building", "Reading mine.example, page 1 of 10")
        if fails:
            raise build_mod.BuildError("Only 2 pages could be read.")
        return building(*args, progress=progress, **kwargs)

    monkeypatch.setattr(build_mod, "build", build)
    call_command("runworker", "--once")
    brief = Brief.objects.get(id=brief_id)
    assert brief.status == ("failed" if fails else "ready"), brief.error
    assert (brief.target, brief.folder, brief.writer_brief) == (85, Folder.objects.get(), WORDS)
    assert brief.writer_brief_revision == 1
    # What the finished brief opens with.
    opened = owner.get(f"/api/briefs/{brief_id}").json()
    assert (opened["folder"]["id"], opened["target"]) == (folder, 85)


@pytest.mark.django_db(transaction=True)
def test_a_share_link_gives_the_progress_and_no_other_setting(owner):
    brief_id = send(owner, "post", "/api/briefs", {"keyword": MAIN}).json()["id"]
    Brief.objects.filter(id=brief_id).update(status="building", progress="Reading a.example, page 1 of 10")
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"can_edit": False}).json()
    shared = Client().get(f"/api/shared/{link['token']}").json()
    assert (shared["status"], shared["progress"]) == ("building", "Reading a.example, page 1 of 10")
    assert not {"folder", "error", "found", "related", "pages", "pages_added"} & set(shared)


@pytest.mark.django_db(transaction=True)
def test_a_share_link_gives_no_progress_once_a_build_is_over(owner, offline_builder, monkeypatch):  # noqa: F811
    building = build_mod.build
    brief_id = send(owner, "post", "/api/briefs", {"keyword": MAIN}).json()["id"]
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"can_edit": False}).json()

    def seen() -> tuple[str, str]:
        shared = Client().get(f"/api/shared/{link['token']}")
        assert "secret detail" not in shared.content.decode()
        return shared.json()["status"], shared.json()["progress"]

    def fails(*args, progress, **kwargs):
        progress("Reading a.example, page 1 of 10")
        assert seen() == ("building", "Reading a.example, page 1 of 10")
        raise build_mod.BuildError("secret detail")

    monkeypatch.setattr(build_mod, "build", fails)
    call_command("runworker", "--once")
    assert seen() == ("failed", "")
    send(owner, "post", f"/api/briefs/{brief_id}/retry")
    assert seen() == ("queued", "")
    monkeypatch.setattr(build_mod, "build", building)
    call_command("runworker", "--once")
    assert seen() == ("ready", "")
    # A rebuild that fails leaves the brief ready, with its error kept from the link.
    monkeypatch.setattr(build_mod, "build", fails)
    send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["levain"]})
    assert seen() == ("queued", "")
    call_command("runworker", "--once")
    assert seen() == ("ready", "") and Brief.objects.get(id=brief_id).error == "secret detail"
    # Even if a row still held some, it would not go out.
    Brief.objects.filter(id=brief_id).update(progress="left over")
    assert seen() == ("ready", "")


def _said(**kwargs) -> list[str]:
    said: list[str] = []
    build_mod.build(MAIN, progress=said.append, **kwargs)
    return [s for s in said if s.startswith("Reading ")]


def test_progress_names_the_page_and_how_far_along(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    said = _said()
    assert said[0] == "Reading main1.example, page 1 of 10"
    assert said[-1] == "Reading main10.example, page 10 of 10" and len(said) == 10


def test_progress_does_not_move_on_for_a_page_that_could_not_be_read(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    read = build_mod.fetch
    closed = {"https://main2.example/p", "https://main3.example/p", "https://main4.example/p"}

    def fetch(url, usable=None, **_):
        return fetched.Fetched(url, None, "none", "HTTP 403") if url in closed else read(url, usable)

    monkeypatch.setattr(build_mod, "fetch", fetch)
    # Twelve sites and three closed: the brief gets nine, and says so as soon as it knows.
    assert [s.split(", ")[1] for s in _said()] == [
        "page 1 of 10",
        "page 2 of 10",
        "page 2 of 10",
        "page 2 of 10",
        *(f"page {n} of 9" for n in range(2, 10)),
    ]


def test_progress_counts_exactly_the_chosen_pages(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    said = _said(only=[f"https://main{n}.example/p" for n in (2, 5, 7)])
    assert said == [f"Reading main{n}.example, page {i} of 3" for i, n in enumerate((2, 5, 7), 1)]


def test_progress_counts_each_keywords_pages_apart(monkeypatch):
    _stub_web(monkeypatch)
    _two_searches(monkeypatch)
    said = _said(also=["rye starter"])
    assert said[0] == f"Reading main1.example, page 1 of 10 for “{MAIN}”"
    # One of its five was read for the main keyword.
    assert said[10:] == [
        f"Reading extra{n}.example, page {n - 2} of 4 for “rye starter”" for n in range(3, 7)
    ]
