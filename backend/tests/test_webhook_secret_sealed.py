"""Webhook signing secrets are kept sealed, never readable. See docs/decisions/0043."""

import hashlib
import hmac

import pytest
from django.core.management import call_command
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test.utils import override_settings

from briefs import linktokens
from publicapi import webhooks
from publicapi.models import Webhook, WebhookDelivery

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
        workspace=two["a"]["workspace"], url=URL, events=["brief.ready"], secret=secret
    )

    stored = Webhook.objects.get(id=hook.id)

    assert stored.secret == secret
    assert stored.secret_sealed != secret
    assert linktokens.unseal(stored.secret_sealed) == secret


def test_two_webhooks_with_one_secret_store_different_ciphertexts(two):  # noqa: F811
    first, second = (
        Webhook.objects.create(
            workspace=two["a"]["workspace"], url=URL, events=["brief.ready"], secret="whsec_same"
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
        workspace=two["a"]["workspace"], url=URL, events=["brief.ready"], secret="whsec_signing"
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
                "INSERT INTO publicapi_webhook (id, workspace_id, url, events, secret, created)"
                " VALUES (gen_random_uuid(), %s, %s, '[\"brief.ready\"]', 'whsec_old', now())",
                [workspace.id, URL],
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
        workspace=two["a"]["workspace"], url=URL, events=["brief.ready"], secret="whsec_back"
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
        workspace=two["a"]["workspace"], url=URL, events=["brief.ready"], secret="whsec_lost"
    )
    try:
        with override_settings(LINK_KEY="a different key"), pytest.raises(RuntimeError, match="link key"):
            migrate(BEFORE)
    finally:
        migrate()

    assert Webhook.objects.get().secret == "whsec_lost"


def test_after_the_link_key_changes_a_delivery_fails_and_says_to_make_the_webhook_again(two, sent):  # noqa: F811
    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"], url=URL, events=["brief.ready"], secret="whsec_gone"
    )
    (delivery,) = webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])

    with override_settings(LINK_KEY="a different key"):
        call_command("runworker", "--once")

    assert sent == []
    delivery.refresh_from_db()
    assert delivery.status == WebhookDelivery.Status.FAILED
    assert delivery.attempts == 0
    assert "Make it again" in delivery.error
    with override_settings(LINK_KEY="a different key"):
        assert Webhook.objects.get(id=hook.id).secret is None


def test_the_secret_is_only_unsealed_to_sign_a_delivery(two, sent, monkeypatch):  # noqa: F811
    Webhook.objects.create(
        workspace=two["a"]["workspace"], url=URL, events=["brief.ready"], secret="whsec_once"
    )
    opened = []
    real = linktokens.unseal
    monkeypatch.setattr(linktokens, "unseal", lambda *a, **k: opened.append(1) or real(*a, **k))

    send_client = two["a"]
    webhooks.queue_event(send_client["workspace"], "brief.ready", send_client["brief"])
    assert opened == []
    call_command("runworker", "--once")

    assert opened == [1]
