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

from accounts.models import Organisation, Workspace
from briefs import linktokens
from briefs.models import Brief, Draft, ShareLink, new_token

from .helpers import DOC, send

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


def test_ending_every_link_locks_them_in_id_order(owner):
    # Deleting a brief locks its links in id order (docs/decisions/0038). If ending them all
    # took another order, each could hold the link the other waits for, and one would fail.
    first, second = make_link(owner), make_link(owner)
    low, high = sorted([first["id"], second["id"]])
    # Put the lower id after the higher one in the table, so a scan finds the higher id
    # first: the order an update without ORDER BY would lock them in.
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("CREATE TEMP TABLE moved AS SELECT * FROM briefs_sharelink WHERE id = %s", [low])
        cursor.execute("DELETE FROM briefs_sharelink WHERE id = %s", [low])
        cursor.execute("INSERT INTO briefs_sharelink SELECT * FROM moved")
        cursor.execute("DROP TABLE moved")

    def end_all() -> int:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_backend_pid()")
            pid = cursor.fetchone()[0]
        started.append(pid)
        call_command("end_links", stdout=StringIO())
        return pid

    def take_high():
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT id FROM briefs_sharelink WHERE id = %s FOR UPDATE NOWAIT", [high])

    started: list[int] = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        with transaction.atomic():
            # Hold the lower link, as a delete that has locked it and wants the next would.
            ShareLink.objects.select_for_update().filter(id=low).get()
            command = pool.submit(_own_connection, end_all)
            deadline = monotonic() + 5
            while not (started and _blocked(started[0])):
                assert monotonic() < deadline, "The command never waited for the held link"
                sleep(0.01)
            # The command waits on the lower link without holding the higher one.
            try:
                pool.submit(_own_connection, take_high).result(timeout=5)
            except OperationalError:
                pytest.fail("Ending links locked a higher id before a lower one")
        command.result(timeout=5)

    assert ShareLink.objects.filter(revoked__isnull=True).count() == 0


def test_the_links_list_never_shows_a_brief_from_another_workspace(owner):
    # Links are made in their brief's workspace. A row that disagrees shows nothing of the other brief.
    mine = ShareLink.objects.get(id=make_link(owner)["id"]).workspace
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    theirs = Brief.objects.create(workspace=other, keyword="their secret keyword", country="AU")
    ShareLink.objects.create(workspace=mine, brief=theirs, can_edit=True)

    listed = send(owner, "get", "/api/links")

    assert listed.status_code == 200
    assert [row["keyword"] for row in listed.json()] == ["sourdough starter"]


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
