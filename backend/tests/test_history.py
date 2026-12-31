"""No save loses more than about two sentences without a copy. See docs/decisions/0128."""

from datetime import timedelta

import pytest
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.utils import timezone

from accounts.models import BriefAssignment, User, Workspace, WorkspaceAccess
from briefs import history
from briefs.models import Brief, Draft, DraftVersion, ShareLink
from publicapi.models import ApiToken

from .helpers import member_of, send
from .test_shared_links import SIDEBAR

pytestmark = pytest.mark.django_db(transaction=True)

BASE = [f"start{n}" for n in range(60)]
# Only words BASE already has, in an order it doesn't.
COMMON = [BASE[(n * 7) % 60] for n in range(40)]


def para(words) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": " ".join(words)}]}


def doc(*paragraphs) -> dict:
    return {"type": "doc", "content": [p if isinstance(p, dict) else para(p) for p in paragraphs]}


def image(name: str) -> dict:
    return {"type": "image", "attrs": {"src": f"https://a.example/{name}.png", "alt": ""}}


class Desk:
    """One brief and whoever writes in it."""

    def __init__(self, owner: Client) -> None:
        self.owner = owner
        self.id = send(owner, "post", "/api/briefs", {"keyword": "sourdough"}).json()["id"]

    @property
    def draft(self) -> Draft:
        return Draft.objects.get(brief_id=self.id)

    @property
    def versions(self) -> list[DraftVersion]:
        return list(DraftVersion.objects.filter(brief_id=self.id).order_by("created"))

    @property
    def labels(self) -> list[list[str]]:
        return [[kept["what"] for kept in version.labels] for version in self.versions]

    def save(self, *paragraphs, client=None, **more):
        body = {"doc": doc(*paragraphs), "revision": self.draft.revision, **more}
        answer = send(client or self.owner, "put", f"/api/briefs/{self.id}/draft", body)
        assert answer.status_code == 200, answer.content
        return answer.json()

    def link(self) -> dict:
        return send(self.owner, "post", f"/api/briefs/{self.id}/links", {"can_edit": True}).json()

    def save_link(self, link: dict, *paragraphs, **headers):
        answer = Client().put(
            f"/api/shared/{link['token']}/draft",
            {"doc": doc(*paragraphs), "revision": self.draft.revision},
            content_type="application/json",
            **headers,
        )
        assert answer.status_code == 200, answer.content

    def age(self, **by) -> None:
        Draft.objects.filter(brief_id=self.id).update(history_since=timezone.now() - timedelta(**by))

    def kept(self, *paragraphs) -> bool:
        return any(version.doc == doc(*paragraphs) for version in self.versions)


@pytest.fixture
def desk(owner):
    return Desk(owner)


def test_typing_keeps_nothing_until_ten_minutes_have_passed(desk):
    desk.save(BASE[:20])
    desk.save(BASE[:40])
    assert desk.versions == []
    desk.age(minutes=11)
    desk.save(BASE)
    [version] = desk.versions
    assert version.doc == doc(BASE[:40])
    assert (version.revision, version.saved_by_name, version.saved_via) == (2, "Sam", "app")
    desk.save(BASE + ["more"])
    assert len(desk.versions) == 1


def test_a_new_paragraph_of_words_used_elsewhere_is_kept_when_deleted(desk):
    desk.save(BASE)
    desk.age(minutes=11)
    desk.save(BASE, COMMON)
    desk.save(BASE)
    assert desk.kept(BASE, COMMON)


def test_deleting_slowly_adds_up_and_makes_one_version(desk):
    desk.save(BASE)
    desk.age(minutes=11)
    desk.save(BASE, COMMON)
    for left in range(36, -1, -4):
        desk.save(BASE, COMMON[:left])
    # BASE at ten minutes, then the paragraph with 24 of its words gone.
    assert len(desk.versions) == 2
    assert desk.kept(BASE, COMMON[:16])


def test_a_rewrite_of_the_same_length_is_kept(desk):
    desk.save(BASE)
    desk.age(minutes=11)
    desk.save(BASE, COMMON)
    desk.save(BASE, [f"new{n}" for n in range(40)])
    assert desk.kept(BASE, COMMON)


def test_deleting_what_the_last_version_has_makes_no_more(desk):
    desk.save(BASE, COMMON)
    desk.age(minutes=11)
    desk.save(BASE, COMMON, ["end"])
    for left in range(36, -1, -4):
        desk.save(BASE, COMMON[:left])
    assert len(desk.versions) == 1


def test_moving_a_paragraph_loses_nothing(desk):
    desk.save(BASE, COMMON)
    desk.save(COMMON, BASE)
    assert desk.versions == []


def test_an_image_taken_out_is_kept(desk):
    desk.save(BASE, image("a"))
    desk.save(BASE)
    assert desk.kept(BASE, image("a"))


def test_text_with_no_spaces_counts_by_character(desk):
    text = "発酵種に小麦粉と水を毎日加えて元気に育てる方法を詳しく説明します"
    desk.save([text])
    desk.save(["短い"])
    assert desk.kept([text])


def test_lost_words_in_the_excerpt_count(desk):
    desk.save(BASE, properties={"excerpt": " ".join(COMMON[:30])})
    desk.save(BASE, properties={"excerpt": ""})
    assert [version.excerpt for version in desk.versions] == [" ".join(COMMON[:30])]


def test_two_people_taking_turns_each_keep_the_others(desk):
    other = User.objects.create_user("kim@example.com", "a long enough passphrase", name="Kim")
    member_of(other, Workspace.objects.get().organisation, role="member")
    kim = Client()
    kim.force_login(other)
    desk.save(BASE)
    desk.save(BASE, ["kim"], client=kim)
    desk.save(BASE, ["sam"])
    assert [version.saved_by_name for version in desk.versions] == ["Sam", "Kim"]


def test_a_docs_sync_through_the_writers_own_link_keeps_what_it_replaces(desk):
    link = desk.link()
    desk.save_link(link, BASE, COMMON)
    desk.save_link(link, BASE, HTTP_ORIGIN=SIDEBAR)
    assert desk.kept(BASE, COMMON)
    assert desk.labels == [["before_docs"]]
    # And again when it was the add-on both times.
    again = [f"synced{n}" for n in range(30)]
    desk.save_link(link, BASE, again, HTTP_ORIGIN=SIDEBAR)
    desk.save_link(link, BASE, HTTP_ORIGIN=SIDEBAR)
    assert desk.kept(BASE, again)


def test_the_api_keeps_one_when_it_takes_over_and_not_one_each_save(desk):
    desk.save(BASE)
    user = User.objects.get()
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", user)
    for n in range(4):
        answer = Client().put(
            f"/api/v1/briefs/{desk.id}/draft",
            {"doc": doc(BASE, [f"api{m}" for m in range(n + 1)]), "revision": desk.draft.revision},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {secret}",
        )
        assert answer.status_code == 200, answer.content
    assert desk.labels == [["before_api"]]


def test_an_import_is_labeled_on_the_draft_it_made(desk):
    desk.save(BASE, source="import")
    assert desk.labels == [["imported"]]
    assert desk.kept(BASE)


def test_marking_done_twice_keeps_one_version(desk):
    Brief.objects.filter(id=desk.id).update(status=Brief.Status.READY)
    desk.save(BASE)
    for done in (True, False, True):
        send(desk.owner, "put", f"/api/briefs/{desk.id}/done", {"done": done})
    assert desk.labels == [["done"]]


def test_ticks_changed_without_a_save_are_in_the_version(desk):
    desk.save(BASE)
    Draft.objects.filter(brief_id=desk.id).update(facts_ticked=["a fact"])
    desk.age(minutes=11)
    desk.save(BASE, ["more"])
    assert desk.versions[0].facts_ticked == ["a fact"]


def test_a_draft_from_before_history_is_kept_at_its_first_save(desk):
    desk.save(BASE)
    Draft.objects.filter(brief_id=desk.id).update(history_since=None, saved_via="", saved_by=None)
    desk.save(BASE, ["more"])
    assert desk.kept(BASE)


def test_a_save_that_changes_nothing_keeps_nothing(desk):
    desk.save(BASE)
    desk.age(minutes=11)
    desk.save(BASE)
    assert desk.versions == []


def test_a_version_that_cannot_be_stored_stops_the_save(desk, monkeypatch):
    desk.save(BASE)
    desk.age(minutes=11)

    def fails(*_args, **_kwargs):
        raise DatabaseError("full")

    monkeypatch.setattr(history, "_keep", fails)
    desk.owner.raise_request_exception = False
    body = {"doc": doc(["gone"]), "revision": 1}
    assert send(desk.owner, "put", f"/api/briefs/{desk.id}/draft", body).status_code == 500
    assert desk.draft.doc == doc(BASE)


def test_a_comparison_that_fails_keeps_a_version_and_saves(desk, monkeypatch):
    desk.save(BASE)
    monkeypatch.setattr(history, "_lost", lambda *_: 1 / 0)
    desk.save(BASE, ["more"])
    assert desk.kept(BASE)


def test_links_cannot_fill_the_disk_or_use_up_the_teams_protection(desk, settings):
    settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF = 6_000
    links = [desk.link(), desk.link()]
    for n in range(12):
        origin = {"HTTP_ORIGIN": SIDEBAR} if n % 3 else {}
        desk.save_link(links[n % 2], [f"spam{n}x{m}" for m in range(40)], **origin)
    assert history.link_bytes(desk.draft) <= 6_000
    made = len(desk.versions)
    # The team's own text is still kept when a link clears it.
    desk.save(BASE, COMMON)
    desk.save_link(links[0], ["cleared"])
    assert desk.kept(BASE, COMMON)
    # And so is a link's, once an hour.
    desk.save_link(links[0], ["x"])
    assert len(desk.versions) == made + 2
    desk.age(minutes=61)
    desk.save_link(links[0], ["y"])
    assert desk.kept(["x"])


def test_a_links_properties_count_toward_its_room_too(desk, settings):
    settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF = 10_000
    link = desk.link()
    for n in range(20):
        words = " ".join(f"p{n}x{m}" for m in range(30))
        body = {"doc": doc(), "revision": desk.draft.revision, "description": words}
        answer = Client().put(f"/api/shared/{link['token']}/draft", body, content_type="application/json")
        assert answer.status_code == 200, answer.content
    assert 2 <= len(desk.versions) < 10


def test_the_list_never_loads_what_links_kept(desk, settings, django_assert_max_num_queries):
    link = desk.link()
    for n in range(3):
        desk.save_link(link, [f"w{n}x{m}" for m in range(40)])
    settings.MAX_LINK_HISTORY_BYTES_PER_BRIEF = 1
    draft = desk.draft
    brief = draft.brief
    with django_assert_max_num_queries(5) as asked:
        assert history.link_filling(brief, draft) is not None
    assert not [q["sql"] for q in asked.captured_queries if '"doc"' in q["sql"]]


def test_a_name_postgres_cannot_hold_is_refused(desk):
    desk.save(BASE)
    body = {"name": "a\x00b", "revision": desk.draft.revision}
    answer = send(desk.owner, "post", f"/api/briefs/{desk.id}/versions", body)
    assert answer.status_code == 422, answer.content


def test_a_draft_of_nothing_but_symbols_is_not_blank(desk):
    desk.save(["\U0001f331 \u2192 \U0001fab4"])
    desk.age(minutes=11)
    desk.save()
    assert desk.kept(["\U0001f331 \u2192 \U0001fab4"])


def test_links_and_guests_note_where_their_history_starts(desk):
    desk.save(BASE)
    desk.save(BASE, ["more"])
    desk.link()
    assert ShareLink.objects.get().history_from == 2
    guest = User.objects.create_user("g@example.com", "a long enough passphrase")
    workspace = Workspace.objects.get()
    membership = member_of(guest, workspace.organisation)
    WorkspaceAccess.objects.filter(membership=membership).update(role="guest")
    answer = send(desk.owner, "put", f"/api/briefs/{desk.id}/guests/{guest.id}", {})
    assert answer.status_code < 300, answer.content
    assert BriefAssignment.objects.get().history_from == 2


def test_deleting_a_brief_deletes_its_versions(desk):
    desk.save(BASE, source="import")
    assert send(desk.owner, "delete", f"/api/briefs/{desk.id}").status_code == 204
    assert not DraftVersion.objects.exists()


def test_a_copy_of_a_brief_starts_with_no_history(desk):
    desk.save(BASE, source="import")
    Brief.objects.filter(id=desk.id).update(status=Brief.Status.READY, data={"terms": []})
    made = send(desk.owner, "post", f"/api/briefs/{desk.id}/duplicate", {})
    assert made.status_code == 201, made.content
    assert DraftVersion.objects.count() == 1


def test_the_upgrade_starts_existing_links_at_the_draft_they_have():
    executor = MigrationExecutor(connection)
    executor.migrate([("briefs", "0028_brief_imported_from"), ("accounts", "0009_workspace_ai_split")])
    try:
        old = executor.loader.project_state([("briefs", "0028_brief_imported_from")]).apps
        org = old.get_model("accounts", "Organisation").objects.create(name="Org")
        workspace = old.get_model("accounts", "Workspace").objects.create(organisation=org, name="A")
        brief = old.get_model("briefs", "Brief").objects.create(
            workspace=workspace, keyword="rye", country="au"
        )
        old.get_model("briefs", "Draft").objects.create(workspace=workspace, brief=brief, revision=7)
        old.get_model("briefs", "ShareLink").objects.create(
            workspace=workspace, brief=brief, token_hash="x", token_sealed="x"
        )
    finally:
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())
    assert ShareLink.objects.get().history_from == 7
    assert Draft.objects.get().history_since is None
