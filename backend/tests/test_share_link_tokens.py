"""Share link tokens are kept sealed and hashed, never readable. See docs/decisions/0042."""

from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from time import monotonic, sleep

import pytest
from django.core.management import call_command
from django.db import OperationalError, connection, connections, transaction
from django.db.migrations.executor import MigrationExecutor
from django.test import Client
from django.test.utils import override_settings

from accounts.models import Organisation, Workspace, hold_workspace
from briefs import linktokens
from briefs.models import Brief, Draft, ShareLink, new_token

from .helpers import DOC, send, without_workspace_keys

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("briefs", "0010_job_progress_and_result")]


def make_link(owner: Client, **access) -> dict:
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    link = send(owner, "post", f"/api/briefs/{made['id']}/links", {"can_edit": True, **access}).json()
    return {"brief": made["id"], "id": link["id"], "token": link["token"]}


def raw_rows() -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM briefs_sharelink")
        return cursor.fetchall()


def save(client: Client, token: str, revision: int):
    return client.put(
        f"/api/shared/{token}/draft",
        data={"doc": DOC, "revision": revision},
        content_type="application/json",
    )


def migrate(to: list[tuple[str, str]] | None = None) -> None:
    """Migrate to `to`, or with none back to the latest of every app, whatever came after 0011."""
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(to or executor.loader.graph.leaf_nodes())


def test_no_column_holds_the_readable_token(owner):
    link = make_link(owner)

    rows = raw_rows()

    assert len(rows) == 1
    assert not any(link["token"] in str(value) for value in rows[0])
    stored = ShareLink.objects.get(id=link["id"])
    assert stored.token_hash == linktokens.hash_token(link["token"])
    assert stored.token_sealed != link["token"]


def test_a_link_opens_saves_copies_and_ends_as_before(owner):
    link = make_link(owner)
    writer = Client()

    assert writer.get(f"/api/shared/{link['token']}").json()["keyword"] == "sourdough starter"
    assert save(writer, link["token"], 0).status_code == 200
    assert Draft.objects.get(brief_id=link["brief"]).revision == 1

    # Copy again: both lists show the same working link.
    listed = send(owner, "get", f"/api/briefs/{link['brief']}/links").json()
    everywhere = send(owner, "get", "/api/links").json()
    assert [row["token"] for row in listed] == [link["token"]]
    assert [row["token"] for row in everywhere] == [link["token"]]

    assert send(owner, "delete", f"/api/links/{link['id']}").status_code == 204
    assert writer.get(f"/api/shared/{link['token']}").status_code == 404
    assert save(writer, link["token"], 1).status_code == 404


def test_a_token_that_was_never_made_opens_nothing(owner):
    make_link(owner)

    assert Client().get(f"/api/shared/{new_token()}").status_code == 404


def test_each_link_gets_its_own_token(owner):
    first, second = make_link(owner), make_link(owner)

    assert first["token"] != second["token"]
    rows = ShareLink.objects.order_by("created")
    assert len({row.token_hash for row in rows}) == 2


def test_sealing_the_same_token_twice_gives_two_different_copies():
    token = new_token()

    first, second = linktokens.seal(token), linktokens.seal(token)

    assert first != second
    assert linktokens.unseal(first) == linktokens.unseal(second) == token


def test_the_server_command_ends_every_share_link(owner):
    # Including a link copied before the upgrade, which a backup from then holds readable.
    first, second = make_link(owner), make_link(owner)
    ended = make_link(owner)
    send(owner, "delete", f"/api/links/{ended['id']}")
    out = StringIO()

    call_command("end_links", stdout=out)

    assert out.getvalue().startswith("Ended 2 share links.")
    for link in (first, second):
        assert Client().get(f"/api/shared/{link['token']}").status_code == 404
        assert save(Client(), link["token"], 0).status_code == 404
    assert all(row["revoked"] for row in send(owner, "get", "/api/links").json())


def _blocked(pid: int) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT cardinality(pg_blocking_pids(%s)) > 0", [pid])
        return cursor.fetchone()[0]


def _own_connection(action):
    try:
        return action()
    finally:
        connections.close_all()


def _pid() -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_backend_pid()")
        return cursor.fetchone()[0]


def test_ending_every_link_and_deleting_a_brief_lock_its_links_in_one_order(owner):
    # Both lock a brief's links in id order (docs/decisions/0038). If either took another
    # order, each could hold the link the other waits for, and one would fail.
    link = make_link(owner)
    other = send(owner, "post", f"/api/briefs/{link['brief']}/links", {"can_edit": True}).json()
    low, high = sorted([link["id"], other["id"]])
    # Put the lower id after the higher one in the table, so a scan finds the higher id
    # first: the order an update without ORDER BY would lock them in.
    with transaction.atomic(), connection.cursor() as cursor:
        # Locked as the app would, so the lock-order check reads this setup like any write.
        workspace_id = ShareLink.objects.get(id=low).workspace_id
        hold_workspace(workspace_id)
        list(ShareLink.objects.select_for_update().filter(id=low).values_list("id", flat=True))
        cursor.execute("CREATE TEMP TABLE moved AS SELECT * FROM briefs_sharelink WHERE id = %s", [low])
        cursor.execute("DELETE FROM briefs_sharelink WHERE id = %s", [low])
        cursor.execute(
            "INSERT INTO briefs_sharelink SELECT * FROM moved WHERE workspace_id = %s", [workspace_id]
        )
        cursor.execute("DROP TABLE moved")

    waiting: dict[str, int] = {}

    def end_all() -> None:
        waiting["end_links"] = _pid()
        call_command("end_links", stdout=StringIO())

    def delete_brief() -> int:
        waiting["delete"] = _pid()
        return send(owner, "delete", f"/api/briefs/{link['brief']}").status_code

    def take_high() -> None:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT id FROM briefs_sharelink WHERE id = %s FOR UPDATE NOWAIT", [high])

    with ThreadPoolExecutor(max_workers=3) as pool:
        with transaction.atomic():
            # Hold the lower link, so both have to wait for it.
            ShareLink.objects.select_for_update().filter(id=low).get()
            ending = pool.submit(_own_connection, end_all)
            deleting = pool.submit(_own_connection, delete_brief)
            deadline = monotonic() + 5
            while not (len(waiting) == 2 and all(_blocked(pid) for pid in waiting.values())):
                assert monotonic() < deadline, "Ending links and deleting the brief never both waited"
                sleep(0.01)
            # Each waits on the lower link without holding the higher one.
            try:
                pool.submit(_own_connection, take_high).result(timeout=5)
            except OperationalError:
                pytest.fail("A higher link was locked before a lower one")
        # Let go: both finish, neither is chosen as a deadlock victim.
        ending.result(timeout=5)
        assert deleting.result(timeout=5) == 204

    assert not Brief.objects.filter(id=link["brief"]).exists()
    assert not ShareLink.objects.exists()


def test_the_links_list_never_shows_a_brief_from_another_workspace(owner):
    # Links are made in their brief's workspace. A row that disagrees shows nothing of the other brief.
    mine = ShareLink.objects.get(id=make_link(owner)["id"]).workspace
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(workspace=other, keyword="their secret keyword", country="AU")
    with without_workspace_keys("briefs_sharelink"):
        ShareLink.objects.create(workspace=mine, brief=theirs, can_edit=True)

        listed = send(owner, "get", "/api/links")

        assert listed.status_code == 200
        assert [row["keyword"] for row in listed.json()] == ["sourdough starter"]


def test_a_briefs_links_list_never_opens_another_workspaces_brief(owner):
    # The same mismatched row, reached through the brief's own list: the brief is not ours, so 404.
    mine = ShareLink.objects.get(id=make_link(owner)["id"]).workspace
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(workspace=other, keyword="their secret keyword", country="AU")
    with without_workspace_keys("briefs_sharelink"):
        ShareLink.objects.create(workspace=mine, brief=theirs, can_edit=True)

        listed = send(owner, "get", f"/api/briefs/{theirs.id}/links")

        assert listed.status_code == 404
        assert "their secret keyword" not in listed.content.decode()


def _other_workspace() -> Workspace:
    return Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")


def test_a_sealed_token_that_is_not_the_links_own_is_never_sent(owner):
    # A bad repair or import could copy another workspace's sealed token into this row.
    mine = ShareLink.objects.get(id=make_link(owner)["id"])
    other = _other_workspace()
    theirs_brief = Brief.objects.create(workspace=other, keyword="their keyword", country="AU")
    theirs = ShareLink.objects.create(workspace=other, brief=theirs_brief, can_edit=True)
    ShareLink.objects.filter(id=mine.id).update(token_sealed=theirs.token_sealed)

    for address in ("/api/links", f"/api/briefs/{mine.brief_id}/links"):
        listed = send(owner, "get", address).json()
        assert [(row["id"], row["token"]) for row in listed] == [(str(mine.id), None)]
    assert ShareLink.objects.get(id=mine.id).token is None


def test_undoing_the_migration_stops_at_a_sealed_token_that_is_not_the_links_own(owner):
    first, second = make_link(owner), make_link(owner)
    sealed = ShareLink.objects.get(id=second["id"]).token_sealed
    ShareLink.objects.filter(id=first["id"]).update(token_sealed=sealed)
    try:
        with pytest.raises(RuntimeError, match="not its own"):
            migrate(BEFORE)
    finally:
        migrate()
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM briefs_sharelink")
        assert cursor.fetchone() == (2,)


def test_a_brief_never_shows_the_label_of_another_workspaces_link(owner):
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"}).json()
    brief = Brief.objects.get(id=made["id"])
    with without_workspace_keys("briefs_sharelink"):
        ShareLink.objects.create(
            workspace=_other_workspace(), brief=brief, label="Their writer Pat", can_edit=True
        )

        listed = send(owner, "get", "/api/briefs").json()["items"]
        assert [row["shared_with"] for row in listed] == [None]
        assert send(owner, "get", f"/api/briefs/{made['id']}").json()["shared_with"] is None


def test_an_ended_link_is_never_sent_again(owner):
    link = make_link(owner)
    assert send(owner, "delete", f"/api/links/{link['id']}").status_code == 204

    for address in ("/api/links", f"/api/briefs/{link['brief']}/links"):
        listed = send(owner, "get", address).json()
        assert [(row["id"], row["token"]) for row in listed] == [(link["id"], None)]
        assert listed[0]["revoked"] is not None


def test_after_the_link_key_changes_links_still_open_but_cannot_be_copied(owner):
    link = make_link(owner)

    with override_settings(LINK_KEY="a different key"):
        assert Client().get(f"/api/shared/{link['token']}").status_code == 200
        listed = send(owner, "get", "/api/links").json()

    assert listed[0]["token"] is None
    assert send(owner, "get", "/api/links").json()[0]["token"] == link["token"]


def test_the_link_key_is_what_seals_a_token():
    sealed = linktokens.seal("tok", key="one key")

    assert linktokens.unseal(sealed, key="one key") == "tok"
    assert linktokens.unseal(sealed, key="another key") is None


def test_a_link_made_before_the_upgrade_still_opens_and_is_no_longer_readable(owner):
    link = make_link(owner, can_edit_brief=True)
    ShareLink.objects.filter(id=link["id"]).delete()
    migrate(BEFORE)
    try:
        old_token = "made-before-the-upgrade-" + "x" * 8
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO briefs_sharelink (id, workspace_id, brief_id, token, label, can_edit,"
                " can_edit_brief, created) SELECT gen_random_uuid(), workspace_id, id, %s, 'Old',"
                " true, false, now() FROM briefs_brief WHERE id = %s",
                [old_token, link["brief"]],
            )
    finally:
        migrate()

    assert not any(old_token in str(value) for row in raw_rows() for value in row)
    writer = Client()
    assert writer.get(f"/api/shared/{old_token}").json()["keyword"] == "sourdough starter"
    assert save(writer, old_token, 0).status_code == 200
    assert [row["token"] for row in send(owner, "get", "/api/links").json()] == [old_token]


def test_undoing_the_migration_gives_the_readable_token_back(owner):
    link = make_link(owner)
    migrate(BEFORE)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT token FROM briefs_sharelink WHERE id = %s", [link["id"]])
            assert cursor.fetchone() == (link["token"],)
    finally:
        migrate()

    assert Client().get(f"/api/shared/{link['token']}").status_code == 200
