"""The briefs list: search, sort, filter and page in the database; rename and duplicate."""

from datetime import timedelta

import pytest
from django.utils import timezone

from accounts.models import Organisation, Workspace
from briefs.models import Brief, Draft, Job, ShareLink

from .helpers import send

pytestmark = pytest.mark.django_db(transaction=True)

DATA = {"keyword": "x", "terms": [{"term": "flour"}]}


def make(workspace, keyword, *, status="ready", score=None, age=0, title="", target=80):
    brief = Brief.objects.create(
        workspace=workspace, keyword=keyword, title=title, country="AU", status=status, target=target
    )
    Draft.objects.create(workspace=workspace, brief=brief, score=score)
    stamp = timezone.now() - timedelta(days=age)
    Brief.objects.filter(pk=brief.pk).update(created=stamp, updated=stamp)
    Draft.objects.filter(brief=brief).update(updated=stamp)
    return brief


def listed(client, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    response = client.get(f"/api/briefs?{query}")
    assert response.status_code == 200, response.content
    return response.json()


def names(body):
    return [b["keyword"] for b in body["items"]]


@pytest.fixture
def space(owner):
    return Workspace.objects.get()


@pytest.fixture
def several(space):
    make(space, "sourdough starter", score=70, age=3)
    make(space, "banana bread", score=90, age=1, title="Weekend loaf")
    make(space, "croissant", score=None, age=2, status="building")
    make(space, "apple pie", score=40, age=5, status="failed")
    make(space, "Brioche", score=None, age=4, status="choosing")


def test_search_matches_keyword_and_title_in_any_case(owner, several):
    assert names(listed(owner, q="BREAD")) == ["banana bread"]
    assert names(listed(owner, q="weekend")) == ["banana bread"]
    assert names(listed(owner, q="  zzz ")) == []
    assert listed(owner, q="zzz")["total"] == 0


def test_each_sort_and_direction(owner, several):
    assert names(listed(owner)) == ["banana bread", "croissant", "sourdough starter", "Brioche", "apple pie"]
    assert names(listed(owner, sort="updated", direction="asc"))[0] == "apple pie"
    assert names(listed(owner, sort="created"))[:2] == ["banana bread", "croissant"]
    assert names(listed(owner, sort="created", direction="asc"))[0] == "apple pie"
    assert names(listed(owner, sort="keyword")) == [
        "apple pie",
        "banana bread",
        "Brioche",
        "croissant",
        "sourdough starter",
    ]
    assert names(listed(owner, sort="keyword", direction="desc"))[0] == "sourdough starter"
    by_score = names(listed(owner, sort="score"))
    assert by_score[:3] == ["banana bread", "sourdough starter", "apple pie"]  # unscored last
    assert names(listed(owner, sort="score", direction="asc"))[:3] == [
        "apple pie",
        "sourdough starter",
        "banana bread",
    ]


def test_updated_follows_the_draft_too(owner, space, several):
    old = Brief.objects.get(keyword="apple pie")
    Draft.objects.filter(brief=old).update(updated=timezone.now())
    assert names(listed(owner))[0] == "apple pie"


def test_filter_by_state_and_counts(owner, several):
    assert names(listed(owner, state="ready")) == ["banana bread", "sourdough starter"]
    assert names(listed(owner, state="building")) == ["croissant"]
    assert names(listed(owner, state="choosing")) == ["Brioche"]
    assert names(listed(owner, state="failed")) == ["apple pie"]
    body = listed(owner, state="failed")
    assert body["total"] == 1
    assert body["counts"] == {"all": 5, "building": 1, "choosing": 1, "ready": 2, "failed": 1, "done": 0}
    # Counts follow the search but not the state filter.
    assert listed(owner, q="bread", state="failed")["counts"]["ready"] == 1
    assert owner.get("/api/briefs?state=nope").status_code == 400
    assert owner.get("/api/briefs?sort=nope").status_code == 400


def test_queued_counts_as_building(owner, space):
    make(space, "queued one", status="queued")
    assert names(listed(owner, state="building")) == ["queued one"]


def test_paging_and_stats(owner, space):
    for i in range(7):
        make(space, f"kw {i}", score=85 if i < 2 else 50, age=i)
    one = listed(owner, page_size=3)
    assert (one["total"], one["page"], one["page_size"], len(one["items"])) == (7, 1, 3, 3)
    assert names(listed(owner, page=3, page_size=3)) == ["kw 6"]
    assert listed(owner, page=9, page_size=3)["items"] == []
    ids = [b["id"] for p in (1, 2, 3) for b in listed(owner, page=p, page_size=3)["items"]]
    assert len(set(ids)) == 7
    ShareLink.objects.create(workspace=space, brief=Brief.objects.get(keyword="kw 0"))
    stats = listed(owner)["stats"]
    assert stats == {"briefs": 7, "at_target": 2, "with_writer": 1, "average_score": 60}


def test_list_uses_a_fixed_number_of_queries(owner, space, django_assert_max_num_queries):
    for i in range(30):
        brief = make(space, f"kw {i}", score=i)
        ShareLink.objects.create(workspace=space, brief=brief)
    with django_assert_max_num_queries(12):
        assert len(listed(owner, page_size=30)["items"]) == 30


def test_other_workspaces_never_show_up(owner, several):
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="O"), name="O")
    make(other, "banana secret", score=99)
    body = listed(owner, q="banana")
    assert names(body) == ["banana bread"]
    assert body["counts"]["all"] == 1 and body["stats"]["briefs"] == 5


def test_rename_changes_the_title_only(owner, space):
    brief = make(space, "sourdough starter", score=70)
    brief.data = DATA
    brief.save()
    done = send(owner, "patch", f"/api/briefs/{brief.id}", {"title": "  Starter   guide "})
    assert done.status_code == 200
    assert done.json()["title"] == "Starter guide"
    brief.refresh_from_db()
    assert (brief.keyword, brief.data, brief.target) == ("sourdough starter", DATA, 80)
    assert listed(owner, q="guide")["items"][0]["keyword"] == "sourdough starter"
    # A target change leaves the name alone, and a blank name clears it.
    assert send(owner, "patch", f"/api/briefs/{brief.id}", {"target": 60}).json()["title"] == "Starter guide"
    assert send(owner, "patch", f"/api/briefs/{brief.id}", {"title": ""}).json()["title"] == ""
    assert send(owner, "patch", f"/api/briefs/{brief.id}", {"title": "x" * 121}).status_code == 422


def test_duplicate_copies_the_built_brief_with_an_empty_draft_and_costs_nothing(owner, space):
    source = make(space, "sourdough starter", score=70, target=75)
    Brief.objects.filter(pk=source.pk).update(
        data=DATA,
        builder="1.2.3",
        also=["levain"],
        pages=["https://example.com/a"],
        terms_added=["rye"],
        terms_off=["salt"],
    )
    Draft.objects.filter(brief=source).update(doc={"type": "doc", "content": []}, revision=4, words=300)
    ShareLink.objects.create(workspace=space, brief=source)
    jobs_before = Job.objects.count()

    made = send(owner, "post", f"/api/briefs/{source.id}/duplicate")
    assert made.status_code == 201
    body = made.json()
    copy = Brief.objects.get(id=body["id"])
    assert copy.id != source.id
    assert (copy.keyword, copy.title, copy.status) == (
        "sourdough starter",
        "sourdough starter (copy)",
        "ready",
    )
    assert (copy.data, copy.builder, copy.also, copy.pages) == (
        DATA,
        "1.2.3",
        ["levain"],
        ["https://example.com/a"],
    )
    assert (copy.terms_added, copy.terms_off, copy.target) == (["rye"], ["salt"], 75)
    assert (body["draft"]["revision"], body["draft"]["words"], body["draft"]["score"]) == (0, 0, None)
    assert body["shared_with"] is None
    assert Job.objects.count() == jobs_before
    source.refresh_from_db()
    assert source.title == ""
    assert send(owner, "post", f"/api/briefs/{copy.id}/duplicate").json()["title"] == (
        "sourdough starter (copy) (copy)"
    )


def test_only_a_finished_brief_can_be_duplicated(owner, space):
    building = make(space, "not yet", status="building")
    assert send(owner, "post", f"/api/briefs/{building.id}/duplicate").status_code == 409
    assert Brief.objects.count() == 1


def test_delete_from_the_list_still_works(owner, space):
    brief = make(space, "gone")
    assert send(owner, "delete", f"/api/briefs/{brief.id}").status_code == 204
    assert listed(owner)["total"] == 0
