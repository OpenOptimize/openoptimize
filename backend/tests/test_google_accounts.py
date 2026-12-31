"""Several Google accounts, apart for Search Console and Google Analytics: docs/decisions/0140."""

import threading
import uuid

import pytest
from django.db import connection as database
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from accounts.models import Organisation, User, Workspace
from googledata import connections, google
from googledata.models import ConnectAttempt, Ending, OrganisationConnection, Property, WorkspaceConnection

from .helpers import send
from .test_google_connection import (  # noqa: F401
    FakeGoogle,
    accounts,
    connect,
    disconnect,
    fake,
    id_token,
    outcome,
    start,
)

pytestmark = pytest.mark.django_db(transaction=True)

SAM, ADA = {"sub": "1001", "email": "sam@agency.example"}, {"sub": "2002", "email": "ada@client.example"}


def as_(fake: FakeGoogle, who: dict) -> None:  # noqa: F811
    """The person picks this account on Google's screen."""
    fake.id_token = id_token(**who)


def told(fake: FakeGoogle) -> int:  # noqa: F811
    return sum(url == google.REVOKE_URL for url, _ in fake.calls)


def grant(n: int, who: dict) -> google.Grant:
    return google.Grant(f"1//token-{n}", who["sub"], who["email"])


def forget_who(row) -> None:
    """As a connection made before accounts had names."""
    type(row).objects.filter(id=row.id).update(subject="", email="")


def test_two_accounts_are_listed_side_by_side(owner, fake):  # noqa: F811
    connect(owner, fake)
    as_(fake, ADA)
    connect(owner, fake)
    connect(owner, fake, "organisation")
    found = accounts(owner)
    assert [(a["level"], a["email"]) for a in found] == [
        ("workspace", "sam@agency.example"),
        ("workspace", "ada@client.example"),
        ("organisation", "ada@client.example"),
    ]
    assert {a["product"] for a in found} == {"search_console"}
    assert len({a["id"] for a in found}) == len({a["revision"] for a in found}) == 3


def test_the_same_account_again_only_renews_it(owner, fake):  # noqa: F811
    connect(owner, fake)
    [before] = accounts(owner)
    as_(fake, {**SAM, "email": "sam@new.example"})
    connect(owner, fake)
    [after] = accounts(owner)
    assert after["id"] == before["id"] and after["revision"] != before["revision"]
    assert after["email"] == "sam@new.example"


def test_the_products_are_apart(owner, fake):  # noqa: F811
    connect(owner, fake)
    connect(owner, fake, product="analytics")
    found = accounts(owner)
    assert sorted(a["product"] for a in found) == ["analytics", "search_console"]
    ws = Workspace.objects.get()
    assert [a.product for a in connections.accounts("search_console", ws)] == ["search_console"]
    # Each is asked for a token as its own product.
    for row in WorkspaceConnection.objects.all():
        assert connections.access_token(row, ws) == "ya29.sentinel"


def test_reconnecting_as_someone_else_adds_them_and_says_so(owner, fake):  # noqa: F811
    connect(owner, fake)
    [sam] = accounts(owner)
    url = start(owner, account=sam)
    as_(fake, ADA)
    assert outcome(owner.get(fake.allow(url))) == "another"
    first, second = accounts(owner)
    assert first == sam and second["email"] == "ada@client.example"


def test_reconnecting_an_account_with_no_known_name_fills_it_in(owner, fake):  # noqa: F811
    connect(owner, fake)
    row = WorkspaceConnection.objects.get()
    forget_who(row)
    [old] = accounts(owner)
    assert old["email"] == ""
    assert outcome(owner.get(fake.allow(start(owner, account=old)))) == "connected"
    [now] = accounts(owner)
    assert now["id"] == old["id"] and now["email"] == "sam@agency.example"


def test_an_unnamed_account_that_turns_out_to_be_listed_becomes_that_one(owner, fake):  # noqa: F811
    connect(owner, fake)
    old = WorkspaceConnection.objects.get()
    forget_who(old)
    connect(owner, fake)
    listed = WorkspaceConnection.objects.exclude(id=old.id).get()
    ws = Workspace.objects.get()
    prop = Property.objects.create(
        workspace=ws, site_url="https://a.example/", level="workspace", account=old.id
    )
    shown = next(a for a in accounts(owner) if a["id"] == str(old.id))
    assert outcome(owner.get(fake.allow(start(owner, account=shown)))) == "connected"
    assert WorkspaceConnection.objects.get().id == listed.id
    prop.refresh_from_db()
    assert prop.account == listed.id


def test_two_people_adding_two_accounts_at_once_get_both(owner, fake):  # noqa: F811
    ws, user = Workspace.objects.get(), User.objects.get()
    ready = threading.Barrier(3)
    errors: list[BaseException] = []

    def go(n: int, who: dict) -> None:
        try:
            ready.wait(10)
            connections.save("search_console", "organisation", ws, user.pk, grant(n, who))
        except BaseException as e:
            errors.append(e)
        finally:
            database.close()

    threads = [threading.Thread(target=go, args=x) for x in enumerate((SAM, ADA, ADA))]
    [t.start() for t in threads]
    [t.join(20) for t in threads]
    assert not errors
    assert sorted(OrganisationConnection.objects.values_list("subject", flat=True)) == ["1001", "2002"]


def test_an_account_of_another_workspace_cannot_be_named(owner, fake):  # noqa: F811
    connect(owner, fake)
    [theirs] = accounts(owner)
    second = Workspace.objects.create(organisation=Organisation.objects.get(), name="Second")
    send(owner, "post", "/api/session/workspace", {"workspace": str(second.id)})
    assert accounts(owner) == []
    body = {"product": "search_console", "level": "workspace"}
    body |= {"account": theirs["id"], "revision": theirs["revision"]}
    assert send(owner, "post", "/api/google/connect", body).status_code == 409
    assert disconnect(owner, account=theirs).status_code == 409
    assert WorkspaceConnection.objects.count() == 1 and not ConnectAttempt.objects.exists()


# --- telling Google ------------------------------------------------------------------------


def test_google_is_told_once_nothing_else_uses_the_account(owner, fake):  # noqa: F811
    connect(owner, fake)
    connect(owner, fake, product="analytics")
    as_(fake, ADA)
    connect(owner, fake)
    sam = [a for a in accounts(owner) if a["email"] == "sam@agency.example"]
    first = disconnect(owner, account=sam[0]).json()
    assert first["ended"] == "shared" and told(fake) == 0
    assert not Ending.objects.exists()
    assert len(first["accounts"]) == 2
    # The other product goes on working.
    row = WorkspaceConnection.objects.get(id=sam[1]["id"])
    assert connections.access_token(row, Workspace.objects.get()) == "ya29.sentinel"
    assert disconnect(owner, account=sam[1]).json()["ended"] == "ended" and told(fake) == 1


@pytest.mark.parametrize("which", ["this", "other"])
def test_google_is_not_told_while_an_unnamed_account_may_be_the_same(owner, fake, which):  # noqa: F811
    connect(owner, fake)
    as_(fake, ADA)
    connect(owner, fake)
    sam, ada = WorkspaceConnection.objects.order_by("connected")
    forget_who(sam if which == "this" else ada)
    shown = next(a for a in accounts(owner) if a["id"] == str(sam.id))
    assert disconnect(owner, account=shown).json()["ended"] == "shared" and told(fake) == 0


def test_an_unnamed_account_on_its_own_is_ended(owner, fake):  # noqa: F811
    connect(owner, fake)
    forget_who(WorkspaceConnection.objects.get())
    assert disconnect(owner).json()["ended"] == "ended" and told(fake) == 1


def test_another_organizations_use_of_the_account_is_respected_and_never_named(owner, fake):  # noqa: F811
    connect(owner, fake)
    other = Organisation.objects.create(name="Rival Agency")
    theirs = Workspace.objects.create(organisation=other, name="Secret client")
    row = WorkspaceConnection(workspace=theirs, subject="1001", email="sam@agency.example")
    row.token_sealed, row.connected = connections._seal(row.id, "1//theirs"), timezone.now()
    row.save()
    answer = disconnect(owner)
    assert answer.json()["ended"] == "shared" and told(fake) == 0
    assert "Rival" not in answer.content.decode() and "Secret" not in answer.content.decode()
    assert WorkspaceConnection.objects.get().id == row.id


def test_no_address_reaches_a_log(owner, fake, caplog):  # noqa: F811
    caplog.set_level("DEBUG")
    connect(owner, fake)
    fake.live.clear()
    send(owner, "post", "/api/google/check", {})
    disconnect(owner)
    assert "agency.example" not in "\n".join(r.getMessage() for r in caplog.records)


def test_a_connection_from_before_still_works(owner, fake):  # noqa: F811
    """A row as the upgrade leaves it: the product it was made for, and no name."""
    connect(owner, fake)
    forget_who(WorkspaceConnection.objects.get())
    row = WorkspaceConnection.objects.get()
    assert row.product == "search_console"
    assert connections.access_token(row, Workspace.objects.get()) == "ya29.sentinel"


def test_an_account_gone_since_the_page_was_opened(owner, fake):  # noqa: F811
    connect(owner, fake)
    [seen] = accounts(owner)
    gone = {**seen, "id": str(uuid.uuid4())}
    assert disconnect(owner, account=gone).status_code == 409
    assert accounts(owner) == [seen]


def test_naming_an_old_account_moves_the_properties_of_every_workspace_that_uses_it(owner, fake):  # noqa: F811
    as_(fake, SAM)
    connect(owner, fake, "organisation")
    old = OrganisationConnection.objects.get()
    forget_who(old)
    connect(owner, fake, "organisation")
    [new] = OrganisationConnection.objects.exclude(id=old.id)
    first = Workspace.objects.get()
    second = Workspace.objects.create(organisation=first.organisation, name="Second")
    for ws in (first, second):
        url = "https://www.example.com/"
        Property.objects.create(workspace=ws, site_url=url, level="organisation", account=old.id)
    shown = next(a for a in accounts(owner) if a["id"] == str(old.id))
    assert outcome(owner.get(fake.allow(start(owner, account=shown)))) == "connected"
    assert OrganisationConnection.objects.get().id == new.id
    assert set(Property.objects.values_list("account", flat=True)) == {new.id}


def test_the_migration_keeps_what_an_install_had(owner, fake):  # noqa: F811
    def migrate(to=None):
        executor = MigrationExecutor(database)
        executor.loader.build_graph()
        executor.migrate(to or executor.loader.graph.leaf_nodes())
        return executor.loader.project_state(to or executor.loader.graph.leaf_nodes()).apps

    connect(owner, fake)
    kept = WorkspaceConnection.objects.get()
    ws = Workspace.objects.get()
    try:
        old = migrate([("googledata", "0010_unbroken_since")])
        old.get_model("googledata", "Property").objects.create(
            workspace_id=ws.id, site_url="https://www.example.com/", level="workspace"
        )
    finally:
        migrate()
    row = WorkspaceConnection.objects.get()
    assert (row.id, row.token_sealed) == (kept.id, kept.token_sealed)
    assert (row.product, row.subject, row.email) == ("search_console", "", "")
    prop = Property.objects.get()
    assert prop.account is None
    assert connections.pick(connections.accounts("search_console", ws), prop.level, prop.account) == row
    assert connections.access_token(row, ws) == "ya29.sentinel"
