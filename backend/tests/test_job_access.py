"""Brief builds and page searches check, when they run, that the person who asked still has access.

A job can wait in the queue. If the person who started it (signed in, or through an API token
they made) loses access meanwhile, the job fails with a message they can read and spends nothing.
"""

import pytest
from django.test import Client

from accounts.models import Membership, User, Workspace
from briefs import jobs, sample
from briefs.models import Brief, Job
from engine import build as build_mod
from publicapi.models import ApiToken

from .helpers import send
from .test_publicapi import bearer, make_workspace
from .test_score_split import offline_builder  # noqa: F401 - a fixture

pytestmark = pytest.mark.django_db(transaction=True)

FOUND = [
    {
        "url": f"https://example.com/{n}",
        "domain": f"{n}.example.com",
        "title": "T",
        "note": None,
        "suggested": True,
        "choosable": True,
    }
    for n in range(3)
]


@pytest.fixture
def spent(monkeypatch, offline_builder):  # noqa: F811 - the fixture, used by name
    """Every search a job makes. A build searches and reads pages; a page search only searches."""
    calls: list[str] = []
    build = build_mod.build

    def counted_build(*args, **kwargs):
        calls.append("build")
        return build(*args, **kwargs)

    def counted_find(*args, **kwargs):
        calls.append("search")
        return FOUND

    monkeypatch.setattr(build_mod, "build", counted_build)
    monkeypatch.setattr(build_mod, "find_pages", counted_find)
    return calls


def _start_with_token(choose_pages: bool) -> tuple[Brief, User]:
    workspace, user = make_workspace("token@example.com")
    _, secret = ApiToken.issue(workspace, "builds", user)
    made = Client().post(
        "/api/v1/briefs",
        {"keyword": "sourdough starter", "choose_pages": choose_pages},
        content_type="application/json",
        headers=bearer(secret),
    )
    assert made.status_code == 201, made.content
    return Brief.objects.get(id=made.json()["id"]), user


def _start_in_the_app(owner: Client, choose_pages: bool) -> tuple[Brief, User]:
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "choose_pages": choose_pages})
    assert made.status_code == 201, made.content
    return Brief.objects.get(id=made.json()["id"]), User.objects.get(email="sam@example.com")


def _lose_access(user: User, how: str) -> None:
    if how == "deactivated":
        User.objects.filter(pk=user.pk).update(is_active=False)
    else:
        # A raw delete sends no post_delete, so nothing else stops the job.
        Membership.objects.filter(user=user)._raw_delete("default")


def _second_owner(workspace: Workspace, email: str) -> User:
    user = User.objects.create_user(email, "a long enough passphrase", name=email)
    Membership.objects.create(user=user, organisation=workspace.organisation, role=Membership.Role.OWNER)
    return user


def _the_job(brief: Brief) -> Job:
    return Job.objects.get(payload__brief_id=str(brief.id))


@pytest.mark.parametrize("how", ["removed without the signal", "deactivated"])
@pytest.mark.parametrize("start", ["token", "app"])
@pytest.mark.parametrize("choose_pages", [False, True], ids=["build", "page search"])
def test_a_job_whose_requester_lost_access_fails_and_spends_nothing(request, spent, start, how, choose_pages):
    if start == "token":
        brief, user = _start_with_token(choose_pages)
    else:
        brief, user = _start_in_the_app(request.getfixturevalue("owner"), choose_pages)
    job = _the_job(brief)
    assert job.kind == ("find_pages" if choose_pages else "build_brief")
    assert job.payload["user_id"] == str(user.pk)
    _lose_access(user, how)

    assert jobs.run_next()

    job.refresh_from_db()
    brief.refresh_from_db()
    assert (job.status, job.error, job.result) == ("failed", jobs.NO_ACCESS, {"error": jobs.NO_ACCESS})
    # Others in the workspace read the brief too: it says who lost access.
    assert (brief.status, brief.error) == ("failed", jobs.REQUESTER_LEFT)
    assert spent == []


@pytest.mark.parametrize("choose_pages", [False, True], ids=["build", "page search"])
def test_a_job_whose_requester_got_access_back_runs(spent, choose_pages):
    brief, user = _start_with_token(choose_pages)
    membership = Membership.objects.get(user=user)
    organisation_id, role = membership.organisation_id, membership.role
    Membership.objects.filter(user=user)._raw_delete("default")
    Membership.objects.create(user=user, organisation_id=organisation_id, role=role)

    assert jobs.run_next()

    brief.refresh_from_db()
    assert _the_job(brief).status == "done"
    assert brief.status == ("choosing" if choose_pages else "ready")
    assert spent == (["search"] if choose_pages else ["build"])


@pytest.mark.parametrize("start", ["token", "app"])
@pytest.mark.parametrize("choose_pages", [False, True], ids=["build", "page search"])
def test_a_job_whose_requester_still_has_access_runs_as_before(request, spent, start, choose_pages):
    if start == "token":
        brief, _ = _start_with_token(choose_pages)
    else:
        brief, _ = _start_in_the_app(request.getfixturevalue("owner"), choose_pages)

    assert jobs.run_next()

    brief.refresh_from_db()
    assert (_the_job(brief).status, brief.error) == ("done", "")
    assert brief.status == ("choosing" if choose_pages else "ready")
    assert spent == (["search"] if choose_pages else ["build"])


def test_a_job_queued_before_requesters_were_recorded_runs_as_before(spent):
    """Jobs queued by an older release carry no person, so there is no one to check."""
    brief, user = _start_with_token(choose_pages=False)
    job = _the_job(brief)
    Job.objects.filter(id=job.id).update(payload={"brief_id": str(brief.id)})
    _lose_access(user, "deactivated")

    assert jobs.run_next()

    brief.refresh_from_db()
    assert (_the_job(brief).status, brief.status) == ("done", "ready")
    assert spent == ["build"]


def test_a_token_rebuild_whose_requester_lost_access_keeps_the_brief_it_had(request):
    workspace, author = make_workspace("author@example.com")
    # The brief's author and the token's creator differ: the one who asked is checked.
    user = _second_owner(workspace, "token@example.com")
    _, secret = ApiToken.issue(workspace, "builds", user)
    # The sample is built from its own pages before searches are stood in for and counted.
    brief, _ = sample.install(workspace, author)
    spent = request.getfixturevalue("spent")
    urls = [c["url"] for c in brief.data["competitors"]][: jobs.MIN_PAGES]
    chose = Client().post(
        f"/api/v1/briefs/{brief.id}/pages",
        {"urls": urls},
        content_type="application/json",
        headers=bearer(secret),
    )
    assert chose.status_code == 200, chose.content
    before = Brief.objects.get(id=brief.id)
    assert _the_job(brief).payload["user_id"] == str(user.pk)
    _lose_access(user, "removed without the signal")

    assert jobs.run_next()

    after = Brief.objects.get(id=brief.id)
    assert (after.status, after.error) == ("ready", jobs.REQUESTER_LEFT)
    assert after.data == before.data
    assert after.pages == brief.pages  # the choice that was not built goes back
    assert spent == []


def test_every_way_into_the_build_queue_records_who_asked(owner):
    workspace = Workspace.objects.get()
    user = User.objects.get(email="sam@example.com")
    # Someone else wrote the brief: the job records who asked, not who wrote it.
    brief, _ = sample.install(workspace, _second_owner(workspace, "author@example.com"))
    asked = str(user.pk)

    urls = [c["url"] for c in brief.data["competitors"]][: jobs.MIN_PAGES]
    assert send(owner, "post", f"/api/briefs/{brief.id}/pages", {"urls": urls}).status_code == 200
    assert _the_job(brief).payload["user_id"] == asked

    Job.objects.all().delete()
    Brief.objects.filter(id=brief.id).update(status=Brief.Status.READY)
    terms = send(owner, "put", f"/api/briefs/{brief.id}/terms", {"off": [], "added": ["rye flour"]})
    assert terms.status_code == 200, terms.content
    assert _the_job(brief).payload["user_id"] == asked

    Job.objects.all().delete()
    Brief.objects.filter(id=brief.id).update(status=Brief.Status.FAILED)
    assert send(owner, "post", f"/api/briefs/{brief.id}/retry").status_code == 200
    assert _the_job(brief).payload["user_id"] == asked
