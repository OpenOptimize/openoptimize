"""The public API, its tokens and its webhooks. Above all: nothing crosses from one workspace to another."""

import hashlib
import hmac
import json
import threading

import httpx
import pytest
from django.core.management import call_command
from django.test import Client

from accounts.models import Membership, Organisation, User, Workspace
from briefs import jobs, sample
from briefs.models import Brief, Draft, Job
from publicapi import webhooks
from publicapi.management.commands.openapi import SPEC, spec_text
from publicapi.models import ApiToken, Webhook, WebhookDelivery

from .helpers import DOC, member_of, remove, send

pytestmark = pytest.mark.django_db(transaction=True)


def make_workspace(email: str, role: str = Membership.Role.OWNER) -> tuple[Workspace, User]:
    org = Organisation.objects.create(name=email)
    workspace = Workspace.objects.create(organisation=org, name=email)
    user = User.objects.create_user(email, "a long enough passphrase", name=email)
    member_of(user=user, organisation=org, role=role)
    return workspace, user


def bearer(secret: str) -> dict:
    return {"Authorization": f"Bearer {secret}"}


@pytest.fixture
def two():
    """Two workspaces, each with a ready brief and a token of its own."""
    out = {}
    for name in ("a", "b"):
        workspace, user = make_workspace(f"{name}@example.com")
        brief, _ = sample.install(workspace, user)
        _, secret = ApiToken.issue(workspace, f"{name} token", user)
        out[name] = {"workspace": workspace, "user": user, "brief": brief, "secret": secret}
    return out


@pytest.fixture
def sent(monkeypatch, settings):
    """Every webhook request, caught before it leaves."""
    settings.WEBHOOKS_ALLOW_PRIVATE = True
    calls = []

    def fake(url, body, headers, still_active=None):
        calls.append({"url": url, "body": body, "headers": headers})
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake)
    return calls


# --- tokens -----------------------------------------------------------------


def test_requests_need_a_live_token(two):
    c = Client()
    assert c.get("/api/v1/briefs").status_code == 401
    assert c.get("/api/v1/briefs", headers=bearer("oo_not-a-real-token")).status_code == 401
    assert (
        c.get("/api/v1/briefs", headers={"Authorization": f"Token {two['a']['secret']}"}).status_code == 401
    )
    ok = c.get("/api/v1/me", headers=bearer(two["a"]["secret"]))
    assert ok.status_code == 200
    assert ok.json()["workspace"]["id"] == str(two["a"]["workspace"].id)


def test_a_revoked_token_is_refused(two):
    c = Client()
    headers = bearer(two["a"]["secret"])
    assert c.get("/api/v1/briefs", headers=headers).status_code == 200
    ApiToken.objects.filter(workspace=two["a"]["workspace"]).update(revoked="2026-01-01T00:00Z")
    assert c.get("/api/v1/briefs", headers=headers).status_code == 401


def test_removing_someone_revokes_the_tokens_they_made(owner, two):
    workspace = Workspace.objects.get(name="My workspace")
    alex = User.objects.create_user("alex@example.com", "a long enough passphrase")
    member_of(user=alex, organisation=workspace.organisation, role=Membership.Role.OWNER)
    _, theirs = ApiToken.issue(workspace, "Alex's script", alex)
    _, mine = ApiToken.issue(workspace, "Sam's script", User.objects.get(email="sam@example.com"))
    c = Client()
    assert c.get("/api/v1/me", headers=bearer(theirs)).status_code == 200

    assert send(owner, "delete", f"/api/people/{alex.id}").status_code == 204
    assert c.get("/api/v1/me", headers=bearer(theirs)).status_code == 401
    # Other people's tokens, here and in other workspaces, keep working.
    assert c.get("/api/v1/me", headers=bearer(mine)).status_code == 200
    assert c.get("/api/v1/me", headers=bearer(two["a"]["secret"])).status_code == 200
    # The revoked token stays in the list, so an owner can see what stopped.
    listed = {t["name"]: t["revoked"] for t in owner.get("/api/automation/").json()["tokens"]}
    assert listed["Alex's script"] is not None
    assert listed["Sam's script"] is None


def test_only_the_hash_is_kept_and_last_use_is_noted(two):
    token = ApiToken.objects.get(workspace=two["a"]["workspace"])
    secret = two["a"]["secret"]
    assert secret not in json.dumps(list(ApiToken.objects.values()), default=str)
    assert token.token_hash == hashlib.sha256(secret.encode()).hexdigest()
    assert secret.startswith(token.prefix)
    assert token.last_used is None
    Client().get("/api/v1/me", headers=bearer(secret))
    token.refresh_from_db()
    assert token.last_used is not None


# --- isolation --------------------------------------------------------------


def test_a_token_never_reads_lists_or_scores_another_workspaces_briefs(two):
    c = Client()
    mine, theirs = two["a"], two["b"]
    headers = bearer(mine["secret"])
    listed = c.get("/api/v1/briefs", headers=headers).json()
    assert [i["id"] for i in listed["items"]] == [str(mine["brief"].id)]
    assert listed["total"] == 1
    other = theirs["brief"].id
    assert c.get(f"/api/v1/briefs/{other}", headers=headers).status_code == 404
    blocks = {"blocks": [{"type": "p", "text": "sourdough starter"}]}
    score = c.post(f"/api/v1/briefs/{other}/score", blocks, content_type="application/json", headers=headers)
    assert score.status_code == 404
    pages = c.post(
        f"/api/v1/briefs/{other}/pages", {"urls": []}, content_type="application/json", headers=headers
    )
    assert pages.status_code == 404
    # A brief made with the token lands in the token's workspace.
    made = c.post("/api/v1/briefs", {"keyword": "rye"}, content_type="application/json", headers=headers)
    assert made.status_code == 201
    assert Brief.objects.get(id=made.json()["id"]).workspace == mine["workspace"]
    their_list = c.get("/api/v1/briefs", headers=bearer(theirs["secret"])).json()
    assert made.json()["id"] not in [i["id"] for i in their_list["items"]]


def test_webhooks_only_hear_about_their_own_workspace(two, sent):
    for name in ("a", "b"):
        Webhook.objects.create(
            workspace=two[name]["workspace"],
            url=f"https://{name}.example.com/hook",
            events=["brief.ready", "brief.failed"],
            secret=f"whsec_{name}",
            created_by=two[name]["user"],
        )
    brief = two["a"]["brief"]
    # As if a build of brief A had just finished.
    jobs._settled(
        Job(workspace=two["a"]["workspace"], kind="build_brief", payload={"brief_id": str(brief.id)})
    )
    call_command("runworker", "--once")
    assert [c["url"] for c in sent] == ["https://a.example.com/hook"]
    assert json.loads(sent[0]["body"])["brief"]["id"] == str(brief.id)
    assert not WebhookDelivery.objects.filter(workspace=two["b"]["workspace"]).exists()


# --- endpoints --------------------------------------------------------------


def test_get_a_brief_with_terms_and_score_a_draft(two):
    c = Client()
    headers = bearer(two["a"]["secret"])
    brief_id = two["a"]["brief"].id
    got = c.get(f"/api/v1/briefs/{brief_id}", headers=headers).json()
    assert got["status"] == "ready"
    assert got["terms"] and {"term", "min", "max", "variants"} <= set(got["terms"][0])

    by_doc = c.post(
        f"/api/v1/briefs/{brief_id}/score", {"doc": DOC}, content_type="application/json", headers=headers
    )
    assert by_doc.status_code == 200, by_doc.content
    blocks = [
        {"type": "h1", "text": "Sourdough starter"},
        {"type": "p", "text": "Feed the sourdough starter with flour."},
    ]
    by_blocks = c.post(
        f"/api/v1/briefs/{brief_id}/score",
        {"blocks": blocks},
        content_type="application/json",
        headers=headers,
    )
    # The same text as a doc or as blocks gets the same score from the scorer.
    assert by_blocks.json()["score"] == by_doc.json()["score"]
    assert by_doc.json()["words"] == 8
    assert by_doc.json()["terms"][0]["term"]
    # Scoring through the API saves nothing.
    assert Draft.objects.get(brief_id=brief_id).revision == two["a"]["brief"].draft.revision

    neither = c.post(f"/api/v1/briefs/{brief_id}/score", {}, content_type="application/json", headers=headers)
    assert neither.status_code == 400


def test_score_waits_for_a_ready_brief(two):
    Brief.objects.filter(id=two["a"]["brief"].id).update(status=Brief.Status.BUILDING)
    reply = Client().post(
        f"/api/v1/briefs/{two['a']['brief'].id}/score",
        {"blocks": [{"type": "p", "text": "x"}]},
        content_type="application/json",
        headers=bearer(two["a"]["secret"]),
    )
    assert reply.status_code == 409


def test_create_brief_checks_input_and_queues_a_build(two):
    c = Client()
    headers = bearer(two["a"]["secret"])
    bad = c.post(
        "/api/v1/briefs", {"keyword": "x", "country": "ZZ"}, content_type="application/json", headers=headers
    )
    assert bad.status_code == 400
    made = c.post(
        "/api/v1/briefs", {"keyword": "  rye  bread "}, content_type="application/json", headers=headers
    )
    assert made.json()["keyword"] == "rye bread"
    assert made.json()["status"] == "queued"
    assert Job.objects.filter(kind="build_brief", payload__brief_id=made.json()["id"]).exists()


# --- webhook sending --------------------------------------------------------


def test_delivery_is_signed_over_the_exact_body(two, sent):
    hook = Webhook.objects.create(
        workspace=two["a"]["workspace"],
        url="https://a.example.com/hook",
        events=["brief.ready"],
        secret="whsec_x",
        created_by=two["a"]["user"],
    )
    webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])
    call_command("runworker", "--once")
    (call,) = sent
    headers = call["headers"]
    assert headers["OpenOptimize-Event"] == "brief.ready"
    parts = dict(p.split("=", 1) for p in headers["OpenOptimize-Signature"].split(","))
    expected = hmac.new(b"whsec_x", parts["t"].encode() + b"." + call["body"], hashlib.sha256).hexdigest()
    assert hmac.compare_digest(parts["v1"], expected)
    assert webhooks.sign("whsec_x", call["body"], int(parts["t"])) == headers["OpenOptimize-Signature"]
    assert webhooks.sign("whsec_other", call["body"], int(parts["t"])) != headers["OpenOptimize-Signature"]
    delivery = WebhookDelivery.objects.get(webhook=hook)
    assert (delivery.status, delivery.attempts, delivery.response_code) == ("delivered", 1, 200)


def test_a_failed_delivery_is_retried_later_then_given_up(two, sent, monkeypatch):
    monkeypatch.setattr(webhooks, "_post", lambda url, body, headers, still_active: httpx.Response(500))
    Webhook.objects.create(
        workspace=two["a"]["workspace"],
        url="https://a.example.com/hook",
        events=["brief.failed"],
        secret="s",
        created_by=two["a"]["user"],
    )
    (delivery,) = webhooks.queue_event(two["a"]["workspace"], "brief.failed", two["a"]["brief"])
    call_command("runworker", "--once")
    delivery.refresh_from_db()
    assert (delivery.status, delivery.attempts, delivery.response_code) == ("pending", 1, 500)
    retry = Job.objects.get(kind=webhooks.JOB_KIND, status="queued")
    assert (retry.run_after - delivery.last_attempt).total_seconds() == pytest.approx(
        webhooks.BACKOFF[0], abs=1
    )

    # Run the remaining attempts without waiting for them.
    for _ in range(webhooks.MAX_ATTEMPTS):
        Job.objects.filter(status="queued").update(run_after="2000-01-01T00:00Z")
        WebhookDelivery.objects.filter(id=delivery.id).update(next_attempt="2000-01-01T00:00Z")
        call_command("runworker", "--once")
    delivery.refresh_from_db()
    assert delivery.status == "failed"
    assert delivery.attempts == webhooks.MAX_ATTEMPTS
    assert not Job.objects.filter(status="queued").exists()


def test_private_addresses_are_refused_unless_allowed(two, monkeypatch, settings):
    settings.WEBHOOKS_ALLOW_PRIVATE = False
    monkeypatch.setattr(webhooks, "_resolve", lambda host: ["10.0.0.5"])
    with pytest.raises(webhooks.Refused):
        webhooks.check_destination("https://inside.example.com/hook")
    with pytest.raises(webhooks.Refused):
        webhooks.check_url("http://example.com/hook")
    monkeypatch.setattr(webhooks, "_resolve", lambda host: ["93.184.215.14"])
    webhooks.check_destination("https://example.com/hook")
    settings.WEBHOOKS_ALLOW_PRIVATE = True
    monkeypatch.setattr(webhooks, "_resolve", lambda host: ["127.0.0.1"])
    webhooks.check_destination("http://localhost:9000/hook")


def test_events_follow_how_the_build_ended(two):
    brief = two["a"]["brief"]
    assert webhooks.event_for(brief) == "brief.ready"
    brief.error = "The rebuild failed"
    assert webhooks.event_for(brief) == "brief.failed"
    brief.status, brief.error = Brief.Status.FAILED, "x"
    assert webhooks.event_for(brief) == "brief.failed"
    # Choosing again because the build or an extra search failed is a failure too.
    brief.status = Brief.Status.CHOOSING
    assert webhooks.event_for(brief) == "brief.failed"
    brief.error = ""
    assert webhooks.event_for(brief) == "brief.choosing"
    brief.status = Brief.Status.BUILDING
    assert webhooks.event_for(brief) is None


def test_a_failed_build_sends_brief_failed(owner, sent):
    workspace = Workspace.objects.get()
    Webhook.objects.create(
        workspace=workspace,
        url="https://x.example.com",
        events=["brief.failed"],
        secret="s",
        created_by=User.objects.get(email="sam@example.com"),
    )
    # No search keys in tests, so the real builder fails.
    send(owner, "post", "/api/briefs", {"keyword": "sourdough starter"})
    call_command("runworker", "--once")
    assert [json.loads(c["body"])["event"] for c in sent] == ["brief.failed"]


# --- the owner's page -------------------------------------------------------


def test_owner_makes_sees_and_revokes_tokens_and_webhooks(owner, sent):
    made = send(owner, "post", "/api/automation/tokens", {"name": "  CI  "})
    assert made.status_code == 201
    secret = made.json()["secret"]
    assert made.json()["token"]["name"] == "CI"
    assert Client().get("/api/v1/me", headers=bearer(secret)).status_code == 200

    page = owner.get("/api/automation/").json()
    assert page["can_manage"] is True
    assert secret not in json.dumps(page)
    assert page["tokens"][0]["prefix"] == secret[:9]

    hook = send(owner, "post", "/api/automation/webhooks", {"url": "https://hooks.example.com/oo"})
    assert hook.status_code == 201, hook.content
    assert hook.json()["secret"].startswith("whsec_")
    assert hook.json()["webhook"]["events"] == ["brief.ready", "brief.failed"]
    hook_id = hook.json()["webhook"]["id"]
    assert send(owner, "post", "/api/automation/webhooks", {"url": "ftp://x"}).status_code == 400
    assert (
        send(
            owner, "post", "/api/automation/webhooks", {"url": "https://x.example.com", "events": ["nope"]}
        ).status_code
        == 400
    )

    assert send(owner, "post", f"/api/automation/webhooks/{hook_id}/test").status_code == 202
    call_command("runworker", "--once")
    assert json.loads(sent[0]["body"])["event"] == "ping"
    log = owner.get(f"/api/automation/webhooks/{hook_id}/deliveries").json()
    assert log[0]["status"] == "delivered"

    assert send(owner, "delete", f"/api/automation/webhooks/{hook_id}").status_code == 204
    assert send(owner, "post", f"/api/automation/webhooks/{hook_id}/test").status_code == 409
    assert send(owner, "delete", f"/api/automation/tokens/{made.json()['token']['id']}").status_code == 204
    assert Client().get("/api/v1/me", headers=bearer(secret)).status_code == 401


def test_members_and_other_workspaces_cannot_manage(owner, two):
    member = Client(enforce_csrf_checks=True)
    workspace = Workspace.objects.get(name="My workspace")
    user = User.objects.create_user("m@example.com", "a long enough passphrase")
    member_of(user=user, organisation=workspace.organisation, role=Membership.Role.MEMBER)
    member.force_login(user)
    assert member.get("/api/automation/").json() == {
        "can_manage": False,
        "base_url": "http://testserver",
        "tokens": [],
        "webhooks": [],
    }
    assert send(member, "post", "/api/automation/tokens", {"name": "x"}).status_code == 403

    # Another workspace's token and webhook cannot be touched from here.
    other_token = ApiToken.objects.get(workspace=two["b"]["workspace"])
    other_hook = Webhook.objects.create(
        workspace=two["b"]["workspace"],
        url="https://b.example.com",
        secret="s",
        created_by=two["b"]["user"],
    )
    assert send(owner, "delete", f"/api/automation/tokens/{other_token.id}").status_code == 404
    assert send(owner, "delete", f"/api/automation/webhooks/{other_hook.id}").status_code == 404
    assert owner.get(f"/api/automation/webhooks/{other_hook.id}/deliveries").status_code == 404
    assert str(other_token.id) not in owner.get("/api/automation/").content.decode()


def test_automation_page_needs_sign_in_and_csrf(owner):
    assert Client().get("/api/automation/").status_code == 401
    blocked = owner.post("/api/automation/tokens", {"name": "x"}, content_type="application/json")
    assert blocked.status_code == 403


def test_openapi_description_is_up_to_date():
    assert SPEC.read_text("utf-8") == spec_text(), (
        "Run: (cd backend && uv run python manage.py openapi --write)"
    )


# --- access is checked on every use (issue 212) -------------------------------


def _hook_for(workspace, user) -> Webhook:
    return Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/hook",
        events=["brief.ready"],
        secret="whsec_x",
        created_by=user,
    )


def _elsewhere(fn) -> None:
    """Run `fn` on a connection of its own, as another request would. A send holds its job
    until it is recorded (decision 0038), so a removal run inside the send would be part of
    the send's transaction, not one racing it."""
    from django.db import connection

    errors = []

    def run() -> None:
        try:
            fn()
        except BaseException as e:  # noqa: BLE001 - handed back below
            errors.append(e)
        finally:
            connection.close()

    thread = threading.Thread(target=run)
    thread.start()
    thread.join(30)
    assert not thread.is_alive(), "the removal waited on the send"
    if errors:
        raise errors[0]


def _deliver(two, user) -> list:
    _hook_for(two["a"]["workspace"], user)
    webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])
    call_command("runworker", "--once")
    return list(WebhookDelivery.objects.values_list("status", "error"))


def test_a_token_stops_when_its_creator_is_deactivated(two):
    headers = bearer(two["a"]["secret"])
    assert Client().get("/api/v1/me", headers=headers).status_code == 200
    User.objects.filter(pk=two["a"]["user"].pk).update(is_active=False)
    assert Client().get("/api/v1/me", headers=headers).status_code == 401


def test_a_token_stops_when_access_ends_without_the_removal_signal(two):
    headers = bearer(two["a"]["secret"])
    assert Client().get("/api/v1/me", headers=headers).status_code == 200
    # A raw delete sends no post_delete, so the revoke handler never runs.
    Membership.objects.filter(user=two["a"]["user"])._raw_delete("default")
    assert ApiToken.objects.get(workspace=two["a"]["workspace"]).revoked is None
    assert Client().get("/api/v1/me", headers=headers).status_code == 401


def test_a_token_with_no_creator_left_is_refused(two):
    ApiToken.objects.filter(workspace=two["a"]["workspace"]).update(created_by=None)
    assert Client().get("/api/v1/me", headers=bearer(two["a"]["secret"])).status_code == 401


def test_a_token_for_someone_with_access_keeps_working(two):
    # Another person's access ending leaves this one alone.
    Membership.objects.filter(user=two["b"]["user"])._raw_delete("default")
    assert Client().get("/api/v1/me", headers=bearer(two["a"]["secret"])).status_code == 200
    assert Client().get("/api/v1/me", headers=bearer(two["b"]["secret"])).status_code == 401


def test_a_webhook_sends_nothing_when_its_creator_is_deactivated(two, sent):
    User.objects.filter(pk=two["a"]["user"].pk).update(is_active=False)
    assert _deliver(two, two["a"]["user"]) == [
        ("failed", "The person who made the webhook no longer has access")
    ]
    assert sent == []


def test_a_webhook_sends_nothing_when_access_ends_without_the_removal_signal(two, sent):
    Membership.objects.filter(user=two["a"]["user"])._raw_delete("default")
    assert _deliver(two, two["a"]["user"]) == [
        ("failed", "The person who made the webhook no longer has access")
    ]
    assert Webhook.objects.get().revoked is None
    assert sent == []


def test_a_webhook_with_no_creator_left_sends_nothing(two, sent):
    assert _deliver(two, None) == [("failed", "The person who made the webhook no longer has access")]
    assert sent == []


def test_a_webhook_for_someone_with_access_still_sends(two, sent):
    assert _deliver(two, two["a"]["user"]) == [("delivered", "")]
    assert len(sent) == 1


def test_a_membership_elsewhere_does_not_keep_a_token_working(two):
    user = two["a"]["user"]
    headers = bearer(two["a"]["secret"])
    assert Client().get("/api/v1/me", headers=headers).status_code == 200
    member_of(user=user, organisation=two["b"]["workspace"].organisation)
    Membership.objects.filter(user=user, organisation=two["a"]["workspace"].organisation)._raw_delete(
        "default"
    )
    assert Client().get("/api/v1/me", headers=headers).status_code == 401


def test_a_send_under_way_stops_and_says_why_when_the_creator_loses_access(two, monkeypatch):
    sent_to = []

    def fake(url, body, headers, still_active=None):
        _elsewhere(lambda: Membership.objects.filter(user=two["a"]["user"])._raw_delete("default"))
        if not still_active():
            raise webhooks.TurnedOff("The webhook was turned off")
        sent_to.append(url)
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake)
    assert _deliver(two, two["a"]["user"]) == [("failed", webhooks.NO_ACCESS)]
    assert WebhookDelivery.objects.get().history[-1]["error"] == webhooks.NO_ACCESS
    assert sent_to == []


def test_a_send_stopped_by_a_removal_signal_logs_the_turned_off_reason(two, monkeypatch):
    workspace = two["a"]["workspace"]

    def fake(url, body, headers, still_active=None):
        # What removing a person does: the webhook goes off, and the membership goes with it.
        # The workspace first, as the app removes someone (decision 0040, rule 1).
        _elsewhere(lambda: remove(two["a"]["user"].id, workspace.organisation_id))
        if not still_active():
            raise webhooks.TurnedOff("The webhook was turned off")
        return httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", fake)
    assert _deliver(two, two["a"]["user"]) == [("failed", "The webhook was turned off")]
    assert WebhookDelivery.objects.get().history[-1]["error"] == "The webhook was turned off"


def test_a_removal_committing_between_the_two_reads_still_logs_turned_off(two, monkeypatch):
    def fake(url, body, headers, still_active=None):
        if not still_active():
            raise webhooks.TurnedOff("The webhook was turned off")
        return httpx.Response(200)

    def access_ends_as_the_hook_goes_off(hook, delivery):
        # A real removal lands just after the first read: the membership goes, and its signal
        # turns the webhook off and fails the delivery, all in one transaction.
        _elsewhere(lambda: remove(hook.created_by_id, delivery.workspace.organisation_id))
        return False

    monkeypatch.setattr(webhooks, "_post", fake)
    _hook_for(two["a"]["workspace"], two["a"]["user"])
    webhooks.queue_event(two["a"]["workspace"], "brief.ready", two["a"]["brief"])
    real = webhooks._may_hear
    calls = []

    def once_after_claim(hook, delivery):
        # The claim's own check passes; only the send-time check meets the race.
        calls.append(1)
        return real(hook, delivery) if len(calls) == 1 else access_ends_as_the_hook_goes_off(hook, delivery)

    monkeypatch.setattr(webhooks, "_may_hear", once_after_claim)
    call_command("runworker", "--once")
    delivery = WebhookDelivery.objects.get()
    assert (delivery.status, delivery.error) == ("failed", "The webhook was turned off")
    assert delivery.history[-1]["error"] == "The webhook was turned off"


@pytest.mark.parametrize(
    "address", ["64:ff9b::a9fe:a9fe", "fec0::1", "168.63.129.16", "::7f00:1", "10.0.0.1"]
)
def test_a_webhook_cant_reach_a_private_address_in_another_form(settings, monkeypatch, address):
    settings.WEBHOOKS_ALLOW_PRIVATE = False
    monkeypatch.setattr(webhooks, "_resolve", lambda host: ["1.1.1.1", address])
    with pytest.raises(webhooks.Refused):
        webhooks.check_destination("https://hooks.example.com/x")
    monkeypatch.setattr(webhooks, "_resolve", lambda host: ["1.1.1.1", "2606:4700:4700::1111"])
    assert len(webhooks.check_destination("https://hooks.example.com/x")) == 2
