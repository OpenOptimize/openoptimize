"""Webhook signing secrets are kept sealed, never readable. See docs/decisions/0044."""

import hashlib
import hmac
import importlib
import uuid

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test.utils import override_settings

from accounts.models import Membership
from briefs import linktokens
from publicapi import webhooks
from publicapi.models import Webhook, WebhookDelivery, read_secret, seal_secret
from workspaces import archive

from .helpers import send
from .test_publicapi import make_workspace, sent, two  # noqa: F401  (fixtures)

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("publicapi", "0003_delivery_claimed_by")]
URL = "https://a.example.com/hook"


def raw_rows() -> list[tuple]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT * FROM publicapi_webhook")
        return cursor.fetchall()


def migrate(to: list[tuple[str, str]] | None = None) -> None:
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(to or executor.loader.graph.leaf_nodes())


def signature_checks(call: dict, secret: str) -> bool:
    parts = dict(p.split("=", 1) for p in call["headers"]["OpenOptimize-Signature"].split(","))
    expected = hmac.new(
        secret.encode(), parts["t"].encode() + b"." + call["body"], hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(parts["v1"], expected)


def test_a_sealed_secret_round_trips(two):  # noqa: F811
    secret = Webhook.new_secret()
    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret=secret,
    )

    stored = Webhook.objects.get(id=hook.id)

    assert stored.secret == secret
    assert stored.secret_sealed != secret
    assert (
        linktokens.unseal(stored.secret_sealed, purpose=linktokens.WEBHOOK_PURPOSE) == f"{hook.id}:{secret}"
    )


def test_two_webhooks_with_one_secret_store_different_ciphertexts(two):  # noqa: F811
    first, second = (
        Webhook.objects.create(
            workspace=two["a"]["workspace"],
            created_by=two["a"]["user"],
            url=URL,
            events=["brief.ready"],
            secret="whsec_same",
        )
        for _ in range(2)
    )

    assert first.secret_sealed != second.secret_sealed
    assert first.secret == second.secret == "whsec_same"


def test_no_column_holds_the_readable_secret_and_it_is_shown_once(owner):
    made = send(owner, "post", "/api/automation/webhooks", {"url": URL, "events": ["brief.ready"]})

    assert made.status_code == 201, made.content
    secret = made.json()["secret"]
    assert secret.startswith("whsec_")
    (row,) = raw_rows()
    assert not any(secret in str(value) for value in row)
    for reply in (
        owner.get("/api/automation/"),
        owner.get(f"/api/automation/webhooks/{made.json()['webhook']['id']}/deliveries"),
    ):
        assert secret not in reply.content.decode()
        assert Webhook.objects.get().secret_sealed not in reply.content.decode()


def test_a_delivery_is_signed_with_the_unsealed_secret(two, sent):  # noqa: F811
    Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_signing",
    )
    webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])

    call_command("runworker", "--once")

    (call,) = sent
    assert signature_checks(call, "whsec_signing")


def test_a_webhook_made_before_the_upgrade_is_sealed_and_still_signs(two, sent):  # noqa: F811
    workspace = two["a"]["workspace"]
    migrate(BEFORE)
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO publicapi_webhook"
                " (id, workspace_id, created_by_id, url, events, secret, created)"
                " VALUES (gen_random_uuid(), %s, %s, %s, '[\"brief.ready\"]', 'whsec_old', now())",
                [workspace.id, two["a"]["user"].id, URL],
            )
    finally:
        migrate()

    (row,) = raw_rows()
    assert not any("whsec_old" in str(value) for value in row)
    assert Webhook.objects.get().secret == "whsec_old"
    webhooks.queue_event(workspace, "brief.ready", two["a"]["brief"])
    call_command("runworker", "--once")
    (call,) = sent
    assert signature_checks(call, "whsec_old")


def test_undoing_the_migration_gives_the_readable_secret_back(two):  # noqa: F811
    Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_back",
    )
    migrate(BEFORE)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT secret FROM publicapi_webhook")
            assert cursor.fetchall() == [("whsec_back",)]
    finally:
        migrate()

    assert Webhook.objects.get().secret == "whsec_back"


def test_undoing_the_migration_stops_when_the_link_key_changed(two):  # noqa: F811
    Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_lost",
    )
    try:
        with override_settings(LINK_KEY="a different key"), pytest.raises(RuntimeError, match="link key"):
            migrate(BEFORE)
    finally:
        migrate()

    assert Webhook.objects.get().secret == "whsec_lost"


def test_after_the_link_key_changes_a_delivery_fails_and_says_to_make_the_webhook_again(two, sent):  # noqa: F811
    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_gone",
    )
    (delivery,) = webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])

    with override_settings(LINK_KEY="a different key"):
        call_command("runworker", "--once")

    assert sent == []
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.FAILED
    assert delivery.attempts == 0
    assert "Turn it off and add it again" in delivery.error
    with override_settings(LINK_KEY="a different key"):
        assert Webhook.objects.get(id=hook.id).secret is None


def test_the_secret_is_only_unsealed_to_sign_a_delivery(two, sent, monkeypatch):  # noqa: F811
    Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_once",
    )
    opened = []
    real = linktokens.unseal
    monkeypatch.setattr(linktokens, "unseal", lambda *a, **k: opened.append(1) or real(*a, **k))

    mine = two["a"]
    webhooks.queue_event(mine["workspace"], "brief.ready", mine["brief"])
    assert opened == []
    call_command("runworker", "--once")

    assert opened == [1]


def test_a_sealed_secret_moved_to_another_webhook_is_not_read(two):  # noqa: F811
    workspace = two["a"]["workspace"]
    mine = Webhook.objects.create(
        workspace=workspace, created_by=two["a"]["user"], url=URL, events=["brief.ready"], secret="whsec_mine"
    )
    theirs = Webhook.objects.create(
        workspace=two["b"]["workspace"],
        created_by=two["b"]["user"],
        url="https://b.example.com/hook",
        events=["brief.ready"],
        secret="whsec_theirs",
    )

    Webhook.objects.filter(id=mine.id).update(secret_sealed=theirs.secret_sealed)

    assert Webhook.objects.get(id=mine.id).secret is None
    assert Webhook.objects.get(id=theirs.id).secret == "whsec_theirs"


def test_a_share_links_sealed_token_is_not_read_as_a_webhook_secret(two):  # noqa: F811
    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="s",
    )
    Webhook.objects.filter(id=hook.id).update(secret_sealed=linktokens.seal("a-share-link-token"))

    assert Webhook.objects.get(id=hook.id).secret is None


def test_a_swapped_secret_fails_the_delivery_instead_of_signing_with_it(two, sent):  # noqa: F811
    mine = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_mine",
    )
    other = Webhook.objects.create(
        workspace=two["b"]["workspace"],
        created_by=two["b"]["user"],
        url="https://b.example.com/hook",
        events=["brief.ready"],
        secret="whsec_b",
    )
    Webhook.objects.filter(id=mine.id).update(secret_sealed=other.secret_sealed)
    (delivery,) = webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])

    call_command("runworker", "--once")

    assert sent == []
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.FAILED
    # Not "no longer has access": the secret itself is what is refused.
    assert delivery.attempts == 0
    assert "can't be read" in delivery.error


def test_losing_the_key_is_logged_without_the_secret(two, sent, caplog):  # noqa: F811
    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_log",
    )
    webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])

    with (
        override_settings(LINK_KEY="a different key"),
        caplog.at_level("WARNING", logger="publicapi.webhooks"),
    ):
        call_command("runworker", "--once")

    assert any(str(hook.id) in r.getMessage() and "can't be read" in r.getMessage() for r in caplog.records)
    assert "whsec_log" not in caplog.text


def test_the_api_never_unseals_a_secret(owner, monkeypatch):
    opened = []
    real = linktokens.unseal
    monkeypatch.setattr(linktokens, "unseal", lambda *a, **k: opened.append(1) or real(*a, **k))
    made = send(owner, "post", "/api/automation/webhooks", {"url": URL, "events": ["brief.ready"]}).json()
    hook_id = made["webhook"]["id"]

    assert owner.get("/api/automation/").status_code == 200
    assert owner.get(f"/api/automation/webhooks/{hook_id}/deliveries").status_code == 200
    assert send(owner, "post", f"/api/automation/webhooks/{hook_id}/test", {}).status_code == 202

    assert opened == []


def test_sealing_the_same_secret_twice_for_one_webhook_gives_different_ciphertexts():
    hook_id = uuid.uuid4()

    assert seal_secret(hook_id, "whsec_same") != seal_secret(hook_id, "whsec_same")


def test_the_id_may_be_spelled_any_way_when_the_secret_is_set(two):  # noqa: F811
    hook_id = uuid.uuid4()
    hook = Webhook(
        id=str(hook_id).upper(),
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_case",
    )
    hook.save()

    assert Webhook.objects.get(id=hook_id).secret == "whsec_case"
    assert read_secret(hook_id.hex, seal_secret(hook_id, "whsec_x")) == "whsec_x"


def test_a_secret_needs_the_webhooks_id_first_and_a_bad_id_reads_as_unreadable():
    with pytest.raises(ValueError, match="id before its secret"):
        Webhook(id=None, url=URL, events=["brief.ready"]).secret = "whsec_unsaved"

    assert read_secret("not-a-uuid", seal_secret(uuid.uuid4(), "whsec_x")) is None


def test_a_webhook_secret_and_a_share_link_token_are_sealed_with_different_labels():
    hook_id = uuid.uuid4()

    assert linktokens.unseal(seal_secret(hook_id, "whsec_x")) is None
    assert linktokens.unseal(linktokens.seal("a-token"), purpose=linktokens.WEBHOOK_PURPOSE) is None


def test_the_migration_converts_more_than_one_batch_both_ways(two, monkeypatch):  # noqa: F811
    migration = importlib.import_module("publicapi.migrations.0004_webhook_secret_sealed")
    monkeypatch.setattr(migration, "BATCH", 2)
    wanted = {}
    for number in range(5):
        hook = Webhook.objects.create(
            workspace=two["a"]["workspace"],
            created_by=two["a"]["user"],
            url=URL,
            events=["brief.ready"],
            secret=f"whsec_{number}",
        )
        wanted[hook.id] = f"whsec_{number}"
    migrate(BEFORE)
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT id, secret FROM publicapi_webhook")
            assert dict(cursor.fetchall()) == wanted
    finally:
        migrate()

    assert {hook.id: hook.secret for hook in Webhook.objects.all()} == wanted


def test_the_export_writes_no_sealed_secret_if_webhooks_are_ever_exported(two):  # noqa: F811
    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_row",
    )

    row = archive._row(hook)

    assert "secret_sealed" not in row and "secret" not in row
    assert "whsec_row" not in str(row) and hook.secret_sealed not in str(row)


def test_a_webhook_without_a_secret_is_refused(two):  # noqa: F811
    with pytest.raises(ValueError, match="needs a secret"):
        Webhook.objects.create(
            workspace=two["a"]["workspace"], created_by=two["a"]["user"], url=URL, events=["brief.ready"]
        )


def test_undoing_the_migration_skips_a_turned_off_webhook_that_cannot_be_read(two):  # noqa: F811
    from django.utils import timezone

    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        created_by=two["a"]["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_off",
    )
    Webhook.objects.filter(id=hook.id).update(revoked=timezone.now())
    try:
        with override_settings(LINK_KEY="a different key"):
            migrate(BEFORE)
            with connection.cursor() as cursor:
                cursor.execute("SELECT secret FROM publicapi_webhook")
                assert cursor.fetchall() == [("unreadable",)]
    finally:
        migrate()


def test_a_creator_without_access_never_has_the_secret_unsealed(two, sent, monkeypatch):  # noqa: F811
    mine = two["a"]
    Webhook.objects.create(
        workspace=mine["workspace"],
        created_by=mine["user"],
        url=URL,
        events=["brief.ready"],
        secret="whsec_none",
    )
    opened = []
    real = linktokens.unseal
    monkeypatch.setattr(linktokens, "unseal", lambda *a, **k: opened.append(1) or real(*a, **k))
    Membership.objects.filter(user=mine["user"])._raw_delete("default")
    (delivery,) = webhooks.queue_event(mine["workspace"], "brief.ready", mine["brief"])

    # Access is asked first, so a lost link key is not what the person is told.
    with override_settings(LINK_KEY="a different key"):
        call_command("runworker", "--once")

    delivery.refresh_from_db()
    assert opened == []
    assert sent == []
    assert (delivery.status, delivery.error) == (WebhookDelivery.Status.FAILED, webhooks.NO_ACCESS)
