"""Postgres itself refuses a row filed under another workspace than its brief (decision
0060), and the upgrade that adds the keys stops, naming them, if such rows exist."""

import pytest
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from accounts.models import BriefAssignment, Organisation, User, Workspace
from briefs.models import Brief, BriefTag, Draft, DraftVersion, LinkTargets, ShareLink, Tag, Upload
from publishing.models import Publication, PublishConnection

from .helpers import member_of

PASSWORD = "a long enough passphrase"
BEFORE = [("briefs", "0019_brief_page")]
# The last briefs migration in 1.4.0, the release installs upgrade from.
RELEASED = [("briefs", "0018_merge_brief_site_and_page_properties"), ("sites", "0001_sites")]


@pytest.fixture
def place():
    org = Organisation.objects.create(name="Org")
    a = Workspace.objects.create(organisation=org, name="A")
    b = Workspace.objects.create(organisation=org, name="B")
    guest = member_of(User.objects.create_user("g@x.example", PASSWORD), org, role="guest")
    return {
        "a": a,
        "b": b,
        "brief": Brief.objects.create(workspace=a, keyword="sourdough starter", country="au"),
        "other": Brief.objects.create(workspace=b, keyword="rye bread", country="au"),
        "tag": Tag.objects.create(workspace=b, name="Spring"),
        "guest": guest,
    }


def _draft(place, workspace):
    return Draft.objects.create(workspace=workspace, brief=place["brief"])


def _upload(place, workspace):
    return Upload.objects.create(
        workspace=workspace, brief=place["brief"], kind="image/png", size=1, data=b"x"
    )


def _link(place, workspace):
    return ShareLink.objects.create(workspace=workspace, brief=place["brief"])


def _tag(place, workspace):
    return BriefTag.objects.create(workspace=workspace, brief=place["brief"], tag=place["tag"])


def _assignment(place, workspace):
    return BriefAssignment.objects.create(
        workspace=workspace, brief=place["brief"], membership=place["guest"]
    )


def _targets(place, workspace):
    return LinkTargets.objects.create(workspace=workspace, brief=place["brief"], made_from="x")


def _version(place, workspace):
    return DraftVersion.objects.create(
        workspace=workspace,
        brief=place["brief"],
        created=timezone.now(),
        revision=1,
        last_revision=1,
        fingerprint="x",
        size=2,
        doc={},
        featured_mode="first",
        social_mode="featured",
    )


def _publication(place, workspace):
    connection = PublishConnection.objects.create(
        workspace=workspace, name="Live", rest_root="https://a.example.com/wp-json/", password="secret"
    )
    return Publication.objects.create(workspace=workspace, brief=place["brief"], connection=connection)


CHILDREN = {
    "briefs_draft": _draft,
    "briefs_draftversion": _version,
    "briefs_upload": _upload,
    "briefs_sharelink": _link,
    "briefs_linktargets": _targets,
    "briefs_brieftag": _tag,
    "accounts_briefassignment": _assignment,
    "publishing_publication": _publication,
}


def _checked_now():
    """Check the deferred keys now, as a commit would."""
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def _refused(table: str):
    return pytest.raises(IntegrityError, match=f"{table}_brief_same_workspace")


@pytest.fixture
def deferred_again():
    yield
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")


# --- the keys -----------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize("table", CHILDREN)
def test_a_row_in_its_briefs_workspace_is_kept(place, table):
    row = CHILDREN[table](place, place["a"])
    _checked_now()
    assert type(row).objects.filter(id=row.id).exists()


@pytest.mark.django_db
# The row this test adds spans two workspaces on purpose, which the lock check flags too.
@pytest.mark.no_lock_order_check
@pytest.mark.parametrize("table", CHILDREN)
def test_postgres_refuses_a_row_added_under_another_workspace(place, table, deferred_again):
    written = False
    with _refused(table), transaction.atomic():
        CHILDREN[table](place, place["b"])
        # Deferred to commit like Django's own keys, so the write itself goes through.
        written = True
        _checked_now()
    assert written


@pytest.mark.django_db
@pytest.mark.parametrize("table", CHILDREN)
def test_postgres_refuses_a_row_moved_to_another_workspace(place, table, deferred_again):
    row = CHILDREN[table](place, place["a"])
    # Plain SQL, so nothing in Django stands in the way: the database alone refuses.
    with _refused(table), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f'UPDATE "{table}" SET "workspace_id" = %s WHERE "id" = %s', [place["b"].id, row.id])
        _checked_now()


@pytest.mark.django_db
@pytest.mark.parametrize("table", CHILDREN)
def test_postgres_refuses_a_row_moved_to_another_workspaces_brief(place, table, deferred_again):
    row = CHILDREN[table](place, place["a"])
    with _refused(table), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(f'UPDATE "{table}" SET "brief_id" = %s WHERE "id" = %s', [place["other"].id, row.id])
        _checked_now()


@pytest.mark.django_db
@pytest.mark.parametrize("table", CHILDREN)
def test_postgres_refuses_moving_a_brief_away_from_its_rows(place, table, deferred_again):
    CHILDREN[table](place, place["a"])
    with _refused(table), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            'UPDATE "briefs_brief" SET "workspace_id" = %s WHERE "id" = %s',
            [place["b"].id, place["brief"].id],
        )
        _checked_now()


# --- the upgrade ----------------------------------------------------------------


def _migrate(to=None) -> None:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(to or executor.loader.graph.leaf_nodes())


def _keys() -> set[str]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT conname FROM pg_constraint WHERE conname LIKE %s", ["%_brief_same_workspace"])
        return {row[0] for row in cursor.fetchall()}


@pytest.mark.django_db(transaction=True)
def test_an_install_with_briefs_upgrades_and_keeps_them(place):
    for make in CHILDREN.values():
        make(place, place["a"])
    try:
        _migrate(BEFORE)
        assert _keys() == set()
    finally:
        _migrate()
    assert _keys() == {f"{table}_brief_same_workspace" for table in CHILDREN}
    assert Draft.objects.get().brief_id == place["brief"].id
    assert BriefAssignment.objects.get().workspace_id == place["a"].id


@pytest.mark.django_db(transaction=True)
def test_an_install_with_a_mismatched_row_is_refused_and_named(place):
    # Before going back: a later migration gave drafts columns the old table does not have.
    good = _draft(place, place["a"])
    _migrate(BEFORE)
    try:
        bad = _upload(place, place["b"])
        with pytest.raises(RuntimeError) as refused:
            _migrate()
        message = str(refused.value)
        assert "1 row(s) are filed under a different workspace" in message
        assert f"Upload {bad.id} is in workspace {place['b'].id}" in message
        assert f"its brief {place['brief'].id} is in workspace {place['a'].id}" in message
        assert str(good.id) not in message
        # Nothing changed: the rows are as they were and no key was added.
        assert Upload.objects.get(id=bad.id).workspace_id == place["b"].id
        assert _keys() == set()
    finally:
        # No cascade: the tables that came after this migration are not there.
        Upload.objects.filter(workspace=place["b"])._raw_delete("default")
        _migrate()
    assert len(_keys()) == len(CHILDREN)


@pytest.mark.django_db(transaction=True)
def test_a_140_install_with_a_mismatched_row_is_refused_and_upgrades_once_fixed(place):
    good, bad = _draft(place, place["a"]), _link(place, place["a"])
    _migrate(RELEASED)
    try:
        # Written the way 1.4.0 could let it in: by hand, past the app.
        with connection.cursor() as cursor:
            cursor.execute(
                'UPDATE "briefs_sharelink" SET "workspace_id" = %s WHERE "id" = %s', [place["b"].id, bad.id]
            )
        with pytest.raises(RuntimeError, match=f"ShareLink {bad.id} is in workspace {place['b'].id}"):
            _migrate()
        assert _keys() == set()
        # Decision 0060's fix for a link: delete it. Then the upgrade goes through.
        with connection.cursor() as cursor:
            cursor.execute('DELETE FROM "briefs_sharelink" WHERE "id" = %s', [bad.id])
    finally:
        _migrate()
    assert len(_keys()) == len(CHILDREN)
    assert Draft.objects.get().id == good.id and Draft.objects.get().workspace_id == place["a"].id
