"""Reports and links in the public API (docs/decisions/0236)."""

import pytest

from accounts.models import Membership, Workspace, WorkspaceAccess
from publicapi.models import ApiToken
from sharing.models import SiteReport

from .test_performance_screen import fake, site  # noqa: F401 - fixtures
from .test_site_reports import read, share, write

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def ask(client, site):  # noqa: F811
    workspace = Workspace.objects.get()
    maker = Membership.objects.get(organisation=workspace.organisation)
    _token, secret = ApiToken.issue(workspace, "agent", maker.user)

    def run(path: str, status: int = 200):
        got = client.get(f"/api/v1{path}", headers={"Authorization": f"Bearer {secret}"})
        assert got.status_code == status, got.content
        return got.json()

    run.maker = maker
    return run


def test_a_report_says_the_same_as_in_the_app(ask, client, site):  # noqa: F811
    sections = [{"kind": "notes", "text": "A good month."}, {"kind": "totals"}, {"kind": "pages", "rows": 5}]
    live, fixed = write(client, site, sections=sections), write(client, site, sections=sections, fixed=True)
    listed = ask(f"/sites/{site}/site-reports")
    assert {(row["id"], row["fixed"]) for row in listed} == {(live["id"], False), (fixed["id"], True)}
    for report in (live, fixed):
        said, app = ask(f"/site-reports/{report['id']}"), read(client, report)
        app = app.get("seen", app)
        assert said["period"] == app["period"] and said["compared_with"] == app["before"]
        assert [s["answer"] for s in said["sections"]] == [s["answer"] for s in app["sections"]]
        assert said["sections"][0]["text"] == "A good month." and "notes" in said["sections"][1]["answer"]
        assert bool(said["kept_at"]) is said["fixed"]


def test_a_link_is_listed_without_what_would_open_it(ask, client, site):  # noqa: F811
    report = write(client, site, sections=[{"kind": "totals"}])
    link = share(client, site, report, name="Kim", password="a long enough one")
    [said] = ask(f"/sites/{site}/links")
    assert (said["name"], said["report_id"]) == ("Kim", report["id"])
    assert said["has_password"] and said["open"] and said["last_used"] is None
    assert link["token"] not in str(said) and "Owner" not in str(said)


def test_only_for_those_who_see_the_figures_and_only_their_own(ask, client, site):  # noqa: F811
    report = write(client, site, sections=[{"kind": "totals"}])
    paths = [f"/sites/{site}/site-reports", f"/site-reports/{report['id']}", f"/sites/{site}/links"]
    ask.maker.role = Membership.Role.MEMBER
    ask.maker.save()
    WorkspaceAccess.objects.create(workspace=Workspace.objects.get(), membership=ask.maker, role="member")
    for path in paths:
        ask(path, status=403)
    ask.maker.role = Membership.Role.OWNER
    ask.maker.save()
    own = Workspace.objects.get()
    other = Workspace.objects.create(organisation=own.organisation, name="Other")
    SiteReport.objects.update(workspace=other)
    ask(f"/site-reports/{report['id']}", status=404)
    assert ask(f"/sites/{site}/site-reports") == []


def test_one_another_version_kept_is_said_to_be_unreadable(ask, client, site):  # noqa: F811
    report = write(client, site, sections=[{"kind": "totals"}])
    SiteReport.objects.update(about={"what": "was"})
    assert "another version" in ask(f"/site-reports/{report['id']}", status=409)["detail"]
