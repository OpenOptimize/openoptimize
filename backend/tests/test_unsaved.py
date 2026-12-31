"""What a refused save would have written is kept beside the draft. See docs/decisions/0130."""

import pytest
from django.test import Client

from accounts.models import User
from briefs.models import Draft, DraftVersion

from .helpers import send
from .test_history import BASE, COMMON, doc, para
from .test_versions import Reader, person

pytestmark = pytest.mark.django_db(transaction=True)

MINE = [f"mine{n}" for n in range(30)]


@pytest.fixture
def desk(owner):
    return Reader(owner)


def refused(desk, *paragraphs, client=None, revision=0, **more):
    body = {"doc": doc(*paragraphs), "revision": revision, **more}
    return send(client or desk.owner, "post", f"/api/briefs/{desk.id}/draft/unsaved", body)


def by_link(link, *paragraphs, revision=0):
    body = {"doc": doc(*paragraphs), "revision": revision}
    return Client().post(f"/api/shared/{link['token']}/draft/unsaved", body, content_type="application/json")


def test_it_is_kept_in_history_and_the_draft_is_not_touched(desk):
    desk.save(BASE)
    before = Draft.objects.filter(brief_id=desk.id).values().get()
    answer = refused(desk, MINE, seo_title="Mine", slug="mine")
    assert answer.status_code == 200, answer.content
    assert answer.json()["saved"] is False
    assert Draft.objects.filter(brief_id=desk.id).values().get() == before
    [row] = desk.list()["versions"]
    assert row["id"] == answer.json()["id"]
    assert (row["by"], row["labels"][0]["what"]) == ("Sam", "unsaved")
    assert [v["id"] for v in desk.list("?key=true")["versions"]] == [row["id"]]
    held = desk.read(row["id"])
    assert (held["doc"], held["seo_title"], held["slug"]) == (doc(MINE), "Mine", "mine")
    # It can be put back like any other version.
    assert desk.restore(row["id"]).status_code == 200
    assert (desk.draft.doc, desk.draft.seo_title) == (doc(MINE), "Mine")


def test_sent_twice_it_is_kept_once(desk):
    desk.save(BASE)
    first = refused(desk, MINE).json()["id"]
    refused(desk, COMMON)
    assert refused(desk, MINE).json()["id"] == first
    assert len(desk.versions) == 2


def test_a_save_whose_answer_was_lost_has_nothing_missing(desk):
    desk.save(BASE)
    assert refused(desk, BASE).json() == {"id": None, "saved": True}
    assert desk.versions == []


def test_it_does_not_stand_in_for_a_version_of_the_draft(desk):
    desk.save(BASE)
    desk.age(minutes=11)
    desk.save(BASE, COMMON)
    # Someone else holds the same paragraph unsaved, and then it is deleted from the draft.
    refused(desk, BASE, COMMON, ["more"])
    desk.save(BASE)
    assert any(v.doc == doc(BASE, COMMON) and not v.unsaved for v in desk.versions)


def test_only_someone_who_can_write_can_add_one(desk):
    desk.save(BASE)
    assert refused(desk, MINE, client=person("viewer")).status_code == 403
    client = person("guest")
    assert refused(desk, MINE, client=client).status_code in (403, 404)
    guest = User.objects.get(email="guest@example.com")
    assert send(desk.owner, "put", f"/api/briefs/{desk.id}/guests/{guest.id}", {}).status_code < 300
    assert refused(desk, MINE, client=client).status_code == 200
    assert client.get(desk.at).status_code == 403
    assert refused(desk, MINE, client=Client()).status_code == 401
    assert len(desk.versions) == 1


def test_a_link_can_add_one_while_it_can_write_and_is_told_no_id(desk):
    desk.save(BASE)
    link = desk.link()
    answer = by_link(link, MINE)
    assert answer.json() == {"id": None, "saved": False}, answer.content
    [version] = desk.versions
    assert version.unsaved and version.saved_link is not None
    assert send(desk.owner, "delete", f"/api/links/{link['id']}").status_code < 300
    assert by_link(link, COMMON).status_code == 404
    only = send(desk.owner, "post", f"/api/briefs/{desk.id}/links", {"can_edit": False}).json()
    assert by_link(only, COMMON).status_code == 403
    assert len(desk.versions) == 1


def test_copies_from_links_count_towards_their_room(desk, settings):
    settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF = 4_000
    desk.save(BASE)
    link = desk.link()
    answers = [by_link(link, MINE, [f"again{n}"]).status_code for n in range(6)]
    assert answers[0] == 200 and answers[-1] == 413
    assert sum(v.size for v in desk.versions) <= 4_000
    # Someone in the workspace is never refused for it.
    assert refused(desk, MINE).status_code == 200


def test_a_key_in_it_is_taken_out_and_a_bad_one_is_refused(desk):
    desk.save(BASE)
    link = desk.link()
    held = {"type": "image", "attrs": {"src": f"https://x.example/{link['token']}/a.png", "alt": ""}}
    assert refused(desk, para(MINE), held).status_code == 200
    assert link["token"] not in str(DraftVersion.objects.get().doc)
    body = {"doc": {"type": "nonsense"}, "revision": 0}
    assert send(desk.owner, "post", f"/api/briefs/{desk.id}/draft/unsaved", body).status_code in (400, 422)


def test_a_revision_the_draft_never_had_is_refused(desk):
    desk.save(BASE)
    link = desk.link()
    for revision in (-1, 3_000_000_000):
        body = {"doc": {"type": "doc", "content": [para(MINE)]}, "revision": revision}
        path = f"/api/shared/{link['token']}/draft/unsaved"
        assert send(Client(), "post", path, body).status_code == 400
    assert not desk.versions
