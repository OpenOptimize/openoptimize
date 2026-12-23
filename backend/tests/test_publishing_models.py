"""Publishing's tables: the sealed password, one post per brief and connection, workspace
keys, and what deleting a brief or a site does to them. See docs/decisions/0068."""

import json
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.test.utils import override_settings
from django.utils import timezone

from accounts.models import Organisation, User, Workspace
from briefs import linktokens
from briefs.models import Brief, Draft, ShareLink, Upload
from publicapi.models import seal_secret
from publishing.models import (
    Publication,
    PublishAttempt,
    PublishConnection,
    PublishedMedia,
    SeoPlugin,
    default_settings,
    seal_password,
)
from sites.models import Page, Site

from .helpers import send

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "abcd EFGH 1234 ijkl MNOP 5678"
ROOT = "https://www.example.com/wp-json/"


def connect(workspace, **fields) -> PublishConnection:
    return PublishConnection.objects.create(
        **{"workspace": workspace, "name": "Live", "rest_root": ROOT, "password": PASSWORD, **fields}
    )


def a_brief(workspace, keyword="gutter guards") -> Brief:
    brief = Brief.objects.create(workspace=workspace, keyword=keyword, country="AU")
    Draft.objects.create(workspace=workspace, brief=brief)
    return brief


@pytest.fixture
def workspace(owner) -> Workspace:
    return Workspace.objects.get()


@pytest.fixture
def other(workspace) -> Workspace:
    return Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")


# --- the password ---------------------------------------------------------------------------


def test_the_password_seals_on_write_and_reads_back(workspace):
    made = connect(workspace)

    stored = PublishConnection.objects.get(id=made.id)

    assert stored.password == PASSWORD
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM publishing_publishconnection")
        (row,) = cursor.fetchall()
    assert not any(PASSWORD in str(value) for value in row)
    assert PASSWORD not in repr(stored) and PASSWORD not in str(vars(stored))


def test_one_password_seals_differently_each_time(workspace):
    assert connect(workspace).password_sealed != connect(workspace).password_sealed


def test_a_sealed_password_moved_to_another_connection_is_unreadable(workspace, other):
    mine, theirs = connect(workspace), connect(other, password="something else")
    PublishConnection.objects.filter(id=theirs.id).update(password_sealed=mine.password_sealed)

    assert PublishConnection.objects.get(id=theirs.id).password is None


def test_a_password_sealed_with_another_link_key_is_unreadable(workspace):
    made = connect(workspace)
    with override_settings(LINK_KEY="a different key"):
        assert PublishConnection.objects.get(id=made.id).password is None


def test_other_sealed_secrets_never_read_as_a_password(workspace):
    made = connect(workspace)
    link = ShareLink.objects.create(workspace=workspace, brief=a_brief(workspace))
    for sealed in (
        seal_secret(made.id, "whsec_x"),
        linktokens.seal(f"{made.id}:x"),
        link.token_sealed,
        "junk",
    ):
        made.password_sealed = sealed
        assert made.password is None
    # Nor the other way round.
    sealed = seal_password(made.id, PASSWORD)
    assert linktokens.unseal(sealed) is None
    assert linktokens.unseal(sealed, purpose=linktokens.WEBHOOK_PURPOSE) is None


def test_a_connection_needs_a_password_until_it_is_removed(workspace):
    with pytest.raises(ValueError, match="needs a password"):
        PublishConnection.objects.create(workspace=workspace, name="Live", rest_root=ROOT)
    with pytest.raises(ValueError, match="needs a password"):
        connect(workspace, password="")
    made = connect(workspace)
    made.password_sealed, made.removed = "", timezone.now()
    made.save()
    assert PublishConnection.objects.get(id=made.id).password is None


# --- the rows -------------------------------------------------------------------------------


def test_a_connection_starts_with_the_agreed_settings(workspace):
    made = connect(workspace)
    assert made.kind == "wordpress" and not made.suspended
    assert made.who_publishes_live == "members"
    assert made.tokens_publish_live is False and made.description_as_excerpt is False
    assert made.seo_plugin_used == "none"
    made.seo_plugin, made.seo_plugin_override = SeoPlugin.YOAST, ""
    assert made.seo_plugin_used == "yoast"
    made.seo_plugin_override = SeoPlugin.NONE
    assert made.seo_plugin_used == "none"


def test_a_publication_exists_before_its_post_and_its_settings_round_trip(workspace):
    chosen = {
        "post_type": "page",
        "categories": [3, 9],
        "tags": [12],
        "author": 4,
        "status": "future",
        "date": "2027-01-05T09:00:00",
    }
    row = Publication.objects.create(
        workspace=workspace, brief=a_brief(workspace), connection=connect(workspace), settings=chosen
    )
    row.refresh_from_db()
    assert row.settings == chosen and not row.sent
    assert (row.post_id, row.post_link, row.post_status, row.post_modified) == (None, None, None, None)

    # As the first send fills it.
    now = timezone.now().replace(microsecond=0)
    row.post_id, row.post_link, row.post_status = 41, "https://www.example.com/a/", "future"
    row.post_type, row.post_slug, row.post_modified = "page", "a-2", now
    row.sent_revision, row.sent_hash, row.sent_score, row.sent_at = 3, "f" * 64, 81.5, now
    row.save()
    row.refresh_from_db()
    assert row.sent and row.post_slug == "a-2" and row.post_modified == now
    assert row.settings == chosen


def test_each_publication_gets_its_own_settings(workspace):
    connected = connect(workspace)
    first = Publication.objects.create(workspace=workspace, brief=a_brief(workspace), connection=connected)
    first.settings["categories"].append(5)
    second = Publication.objects.create(workspace=workspace, brief=a_brief(workspace), connection=connected)
    assert second.settings == default_settings() and second.settings["categories"] == []


def test_one_publication_per_brief_and_connection(workspace):
    brief, live, staging = a_brief(workspace), connect(workspace), connect(workspace, name="Staging")
    for target in (live, staging):
        Publication.objects.create(workspace=workspace, brief=brief, connection=target)
    with pytest.raises(IntegrityError, match="publishing_one_per_brief"):
        Publication.objects.create(workspace=workspace, brief=brief, connection=live)


def full_set(workspace, site=None):
    """A brief sent once to one connection, with an image."""
    brief, connected = a_brief(workspace), connect(workspace, site=site)
    publication = Publication.objects.create(workspace=workspace, brief=brief, connection=connected)
    attempt = PublishAttempt.objects.create(
        workspace=workspace,
        publication=publication,
        connection=connected,
        user=User.objects.first(),
        action=PublishAttempt.Action.CREATE,
        status="draft",
        sent={"title": "Gutter guards", "content": "<p>Text</p>"},
    )
    upload = Upload.objects.create(workspace=workspace, brief=brief, kind="image/png", size=1, data=b"x")
    media = PublishedMedia.objects.create(
        workspace=workspace,
        upload=upload,
        connection=connected,
        media_id=9,
        address="https://www.example.com/a.png",
        bytes_hash="0" * 64,
    )
    return brief, connected, publication, attempt, upload, media


def test_postgres_refuses_a_removed_connection_with_a_password(workspace):
    row = connect(workspace)
    PublishConnection.objects.filter(id=row.id).update(password_sealed="", removed=timezone.now())

    # A copy read before the removal, saved after it.
    row.removed = timezone.now()
    with pytest.raises(IntegrityError, match="removed_has_no_password"), transaction.atomic():
        row.save(update_fields=["password_sealed"])

    assert PublishConnection.objects.get(id=row.id).password is None


def test_postgres_keeps_an_attempt_on_its_publications_connection(workspace):
    *_, publication, _, _, _ = full_set(workspace)
    staging = connect(workspace, name="Staging")
    with pytest.raises(IntegrityError, match="same_connection"):
        PublishAttempt.objects.create(
            workspace=workspace,
            publication=publication,
            connection=staging,
            action="create",
            status="draft",
        )


# --- workspaces -------------------------------------------------------------------------------


# The row this test makes spans two workspaces on purpose, which the lock check flags too.
@pytest.mark.no_lock_order_check
@pytest.mark.parametrize(
    "case", ["brief", "connection", "publication", "attempt", "media", "upload", "site", "page"]
)
def test_postgres_refuses_a_row_that_points_into_another_workspace(workspace, other, case):
    brief, connected, publication, *_, upload, _ = full_set(other)
    mine, mine_connected, mine_publication, *_ = full_set(workspace)
    second = connect(workspace, name="Second")
    attempt = {"workspace": workspace, "action": "create", "status": "draft"}
    make = {
        "brief": lambda: Publication.objects.create(workspace=workspace, brief=brief, connection=second),
        "connection": lambda: Publication.objects.create(
            workspace=workspace, brief=mine, connection=connected
        ),
        "publication": lambda: PublishAttempt.objects.create(
            publication=publication, connection=mine_connected, **attempt
        ),
        "attempt": lambda: PublishAttempt.objects.create(
            publication=mine_publication, connection=connected, **attempt
        ),
        "media": lambda: PublishedMedia.objects.create(
            workspace=workspace,
            upload=Upload.objects.filter(workspace=workspace).first(),
            connection=connected,
            media_id=1,
            address="x",
            bytes_hash="",
        ),
        "upload": lambda: PublishedMedia.objects.create(
            workspace=workspace, upload=upload, connection=second, media_id=1, address="x", bytes_hash=""
        ),
        "site": lambda: connect(
            workspace, site=Site.objects.create(workspace=other, name="Theirs", home="https://b.example/")
        ),
        "page": lambda: Publication.objects.filter(id=mine_publication.id).update(
            page=Page.objects.create(workspace=other, first_seen=timezone.now(), last_seen=timezone.now())
        ),
    }[case]
    with pytest.raises(IntegrityError, match="same_workspace"), transaction.atomic():
        make()


# --- deleting ---------------------------------------------------------------------------------


def test_deleting_a_brief_deletes_its_publications_and_keeps_the_connection(owner, workspace):
    brief, connected, *_ = full_set(workspace)
    kept = Publication.objects.create(workspace=workspace, brief=a_brief(workspace), connection=connected)

    assert send(owner, "delete", f"/api/briefs/{brief.id}").status_code == 204

    assert list(Publication.objects.all()) == [kept]
    assert not PublishAttempt.objects.exists() and not PublishedMedia.objects.exists()
    assert PublishConnection.objects.get(id=connected.id).password == PASSWORD


# Django's own order, as from a shell, is not the app's.
@pytest.mark.no_lock_order_check
def test_a_brief_deleted_outside_a_transaction_takes_its_images_with_it(workspace):
    brief, *_ = full_set(workspace)

    Brief.objects.in_workspace(workspace).filter(id=brief.id).delete()

    assert not PublishedMedia.objects.exists() and not Upload.objects.exists()


@pytest.mark.no_lock_order_check
@pytest.mark.parametrize("one_at_a_time", [True, False])
def test_a_site_deleted_outside_the_app_leaves_no_password(workspace, one_at_a_time):
    site = Site.objects.create(workspace=workspace, name="Main", home="https://www.example.com/")
    earlier = timezone.now() - timedelta(days=3)
    live, gone = connect(workspace, site=site), connect(workspace, site=site)
    PublishConnection.objects.filter(id=gone.id).update(password_sealed="", removed=earlier)

    site.delete() if one_at_a_time else Site.objects.filter(id=site.id).delete()

    live.refresh_from_db()
    gone.refresh_from_db()
    assert (live.site_id, live.password_sealed, live.password) == (None, "", None)
    assert live.removed is not None and gone.removed == earlier


def test_deleting_a_site_disconnects_it_and_keeps_what_was_sent(owner, workspace):
    site = Site.objects.create(
        workspace=workspace, name="Main", home="https://www.example.com/", is_default=True
    )
    brief, connected, publication, attempt, *_ = full_set(workspace, site=site)
    elsewhere = connect(workspace, name="Another site's")

    assert send(owner, "delete", f"/api/sites/{site.id}").status_code == 204

    connected.refresh_from_db()
    assert connected.site_id is None and connected.removed is not None
    assert connected.password_sealed == "" and connected.password is None
    assert Publication.objects.get().id == publication.id and PublishAttempt.objects.get().id == attempt.id
    elsewhere.refresh_from_db()
    assert elsewhere.removed is None and elsewhere.password == PASSWORD


def test_deleting_an_upload_forgets_where_it_was_sent(workspace):
    *_, upload, media = full_set(workspace)
    upload.delete()
    assert not PublishedMedia.objects.filter(id=media.id).exists()


def test_a_deleted_page_leaves_its_publication(workspace):
    now = timezone.now()
    page = Page.objects.create(
        workspace=workspace, address="https://www.example.com/a", first_seen=now, last_seen=now
    )
    row = Publication.objects.create(
        workspace=workspace, brief=a_brief(workspace), connection=connect(workspace), page=page
    )
    page.delete()
    row.refresh_from_db()
    assert row.page_id is None


def test_sent_json_keeps_exactly_what_was_sent(workspace):
    *_, attempt, _, _ = full_set(workspace)
    attempt.refresh_from_db()
    assert json.loads(json.dumps(attempt.sent)) == {"title": "Gutter guards", "content": "<p>Text</p>"}
